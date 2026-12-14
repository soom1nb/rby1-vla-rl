# 03 시스템 아키텍처

> 목적: 머신·프로세스 배치, 데이터 흐름, 제어 주기·지연 예산, 프로세스 간 인터페이스를 정한다.
> 근거는 `docs/02_repo_survey.md`, 결정은 `docs/12_decisions.md`(ADR-002, 009, 015)에 있다.

- 이 문서는 목표 배치다. 현재는 [통합 안내](../rby1_resfit/README.md)에 따라 로컬 Actor를 에피소드 경계에서 로드하고 개별 NPZ로 학습한다. 별도 Actor 서버와 실장비 어댑터는 현장 구현 대상이다.
- 마지막 수정: 2026-12-14

## 1. 머신 구성

| 머신 | 정체 | 실행하는 것 | 근거 / 상태 |
|---|---|---|---|
| **[RPC]** | 로봇 제어기 `192.168.30.1:50051`(gRPC) | 로봇 펌웨어 | [확인됨] `rby1-lerobot/README.md:11`, `LRR/config_rby1.py:89` |
| **[UPC]** | 로봇 탑재 사용자 PC(ARM64, Jetson으로 보임) | 동기 실행기, 녹화 래퍼, async 클라이언트(π0.5 단독 전체 작업 확인용) | 그리퍼(`/dev/rby1_gripper`), 리더암, 카메라 USB가 UPC에 연결되어 있음 [추정] `rby1-lerobot/README.md:33-46,78-82`, `LRR/gripper.py:54` |
| **[옆PC]** | 로봇 옆 GPU PC | π0.5 ZMQ 서버, residual actor 서버, learner | 사용자 결정(ADR-015). VRAM 여유는 [결정 필요] |
| **[GPU서버]** | 외부 GPU 서버 | π0.5 파인튜닝, norm stats | 사용자 결정. VRAM [결정 필요] → 전체 FT / LoRA 선택 |
| **[개발PC]** | CPU 환경 | 문서, 코드 작성, mock 모드 검증 | [확인됨] `docs/02` §1 |

- 개발 PC에서는 클론한 저장소의 최상위 폴더를 기준으로 한다. UPC와 서버 예시의 경로는 `~/rb`다(ADR-025).
- 네트워크 IP는 config에서만 지정한다.

## 2. 프로세스 구성 (RL 학습, 비교 평가, residual 포함 전체 작업)

```
[UPC] executor (동기, 30 Hz) ──────────────────────────────┐
  ├─ robot: Rby1 서브클래스 (hold 1 s, 실행 명령 로깅)         │ gRPC 스트림
  ├─ chunk_scheduler: k=20마다 π0.5 요청 ──ZMQ REQ──▶ [옆PC] π0.5 서버 (OP zmq_policy_server.py, :5555)
  ├─ residual 요청(매 스텝) ─────────────ZMQ REQ──▶ [옆PC] actor 서버 (:5560 [결정 필요])
  ├─ residual_hook: q_cmd = q_base + J⁺ R_EE←port Δx                     │
  ├─ safety ──▶ stream.send_command ─────────────────────────┴─▶ [RPC]
  ├─ stage_detector (residual ON/OFF 자동 판정)
  ├─ operator_keys (1/0/r/s/x/q)
  └─ episode_logger ──(에피소드 끝, rsync/ZMQ)──▶ [옆PC] episodes/
                                                   │
[옆PC] learner: 오프라인 버퍼 + 온라인 에피소드 → UTD 업데이트 → actor 가중치 저장
[옆PC] actor 서버: 에피소드 시작 때만 최신 가중치를 다시 로드
```

- **residual actor 추론 위치**: 기본안은 [옆PC] actor 서버였다. [결정 필요]
  - 구현(2026-12-14, ADR-028, Q7): UPC 실행기 프로세스 안에서 learner가 낸 actor 스냅숏(`actor/epN.pt`)을 읽어 CPU로 추론한다. 매 스텝 네트워크 왕복이 없다. 지연은 `dry --checkpoint`로 확인한다. 아래 actor 서버 그림과 표의 actor 서버 행은 대안으로 남긴다.
  - 이유: UPC에 GPU용 torch가 필요 없고, 가중치 동기화가 같은 머신 안에서 끝난다.
  - 요청 크기: 손 B 손목 영상을 84×84로 줄이면 약 21 KB, 여기에 proprio를 더한다.
  - 대안: UPC 안에서 직접 추론한다. UPC에서 torch와 GPU를 쓸 수 있는지 확인되면 바꾼다.
- **π0.5 단독 전체 작업 확인**은 공식 async 클라이언트(`lerobot-robot-client --backend=pi05_zmq`)를 그대로 쓴다. RL에는 쓰지 않는다(ADR-002).

## 3. 데이터 흐름

**제어(매 스텝)**
1. 관측(state 16D, 카메라 3대, 그리퍼)
2. 20스텝마다 π0.5 chunk(40×16 절대값)를 받아 a_base_t를 꺼낸다.
3. stage_detector로 residual을 켤지 판정한다.
4. 켜져 있으면 actor 서버에 Δx를 요청한다.
5. residual_hook: q_cmd_B = q_base_B + J⁺(q_base)·R_EE←port·Δx. 나머지 차원은 a_base 그대로 둔다.
6. safety를 통과시킨다.
7. 스트림 명령을 보낸다.
8. 전이를 로깅한다.

**학습(에피소드 단위)**
1. 에피소드 파일(npz/parquet와 영상)을 [옆PC]로 보낸다.
2. learner가 온라인 버퍼에 추가한다.
3. UTD 업데이트를 하고 actor 가중치를 저장한다(버전 번호 포함).
4. actor 서버가 다음 에피소드 시작 때 가중치를 로드한다.

**시연(오프라인)**
1. 녹화: [UPC]에서 v3 형식으로 녹화한다.
2. 변환: v3→v2.1로 변환한다(`third_party/lerobot_conversion`).
3. π0.5 학습: [GPU서버]
4. a_base 사전계산: [옆PC], 동기 스케줄 k=20
5. 오프라인 버퍼 생성: [옆PC]

## 4. 제어 주기와 지연 예산 (30 Hz = 33.3 ms)

| 항목 | 목표 | 측정 방법 | 값 |
|---|---|---|---|
| 관측 읽기(state, 그리퍼 버스, 카메라 3대 `async_read`) | < 10 ms | executor 스텝 타이밍 로그 | [측정 필요] |
| residual 요청 왕복(84×84 영상과 proprio) | < 5 ms | actor 클라이언트 타이머 | [측정 필요] |
| J⁺ + 안전 검사 | < 1 ms | FK·Jacobian 약 4 µs([확인됨] `docs/02` §1) | – |
| `send_command`(스트림) | < 3 ms | 타이머 | [측정 필요] |
| **π0.5 추론 정지 시간**(20스텝마다, 로봇은 마지막 목표 유지) | p99 < 330 ms | 서버 `policy_timing.infer_ms` + 클라이언트 왕복 | [측정 필요] |
| 명령 유지 시간 `control_hold_time` | 약 1 s, **> 최대 정지 시간** | 위 정지 시간 최대값의 3배 이상 | ADR-009 |

- residual 응답이 15 ms 안에 오지 않으면 그 스텝은 residual 0으로 실행한다. `residual_on=false`로 기록하고, 실제 실행된 행동으로 버퍼에 저장한다. [기본안]
- 로봇 쪽 저역통과 5 Hz(`rby1.py:421`)와 `minimum_time` 0.07 s(`config_rby1.py:202`) 때문에 명령 응답이 약 3스텝 늦다. 시연 때와 같은 동역학이므로 유지한다(ADR-008).
- 측정은 12/17 mock 모드에서 1차, 12/18 실로봇 `dry` 모드와 zero-init 실행에서 2차로 한다. 결과는 이 표와 `docs/08` §3에 적는다.

## 5. 프로세스 간 인터페이스

| 송신 → 수신 | 전송 | 형식 | 주기 | 근거 / 상태 |
|---|---|---|---|---|
| executor → π0.5 서버 | ZMQ REQ/REP `tcp://<옆PC>:5555` | msgpack. ndarray는 `{"__ndarray_class__", "as_npy"}`. `{"endpoint":"get_action","data":{"observation":{observation/front_image, left_image, right_image(uint8 HWC), observation/state(16,), prompt}}}` | 20스텝마다 | [확인됨] `OP/src/openpi/serving/zmq_policy_server.py`, `LRA/policy/pi05_zmq.py` |
| π0.5 서버 → executor | 위와 같음 | `{"actions": (40,16) 절대값, "policy_timing": {"infer_ms"}}`. 오류 시 `{"error"}` | – | [확인됨] |
| executor → actor 서버 | ZMQ REQ/REP `:5560` | `{wrist_img(84,84,3) uint8, proprio, a_base(16,), weights_version}` → `{dx(3 또는 4,), weights_version}` | 매 스텝 | [기본안] |
| executor → [RPC] | rby1_sdk 명령 스트림(priority 1) | `BodyComponentBasedCommandBuilder` 안의 팔별 `JointPositionCommandBuilder`, hold 약 1 s | 매 스텝 | [확인됨] `LRR/command_builders.py:225-329` (래퍼로 hold만 변경) |
| executor → learner | rsync | `online/NNNNNN.npz`(`docs/07` §7) | 에피소드마다 | 구현 |
| learner → executor | rsync(실행기가 가져감) | `actor/latest.json`과 `actor/epN.pt` 스냅숏 | 에피소드마다 | 구현 |
| 운영자 → executor | UPC 터미널(ssh) 키 입력. 녹화 때는 보조자가 녹화 래퍼 터미널에서 입력(ADR-023) | 키 매핑 `docs/09` §1, `docs/05` §3-1 | 이벤트 | [기본안] |
