# 12 결정 기록 (ADR), 미결 질문, 폐기된 접근

> 목적: 계획서나 기본안에서 바뀐 결정과 그 이유를 한곳에 남기고, 미결 질문의 담당과 기한을 관리한다.
> 결정이 바뀌면 새 ADR을 추가하고, 이전 ADR의 상태를 "대체됨(ADR-xxx)"으로 고친다. 기존 내용은 지우지 않는다.

- 상태: 초안(ADR-001~026 확정, 미결 질문 진행 중)
- 마지막 수정: 2026-12-14

## 0. ADR 형식

```
### ADR-NNN 제목
- 날짜 / 상태(제안·확정·대체됨) / 결정자
- 배경: 왜 정해야 했나
- 결정: 무엇을 하기로 했나
- 영향: 바뀌는 문서·코드, 대가
```

## 1. ADR

### ADR-001 작업 변경: 책상 위 케이블, 손 A/B 역할
- 2026-12-14 / 확정 / 사용자
- 배경: 계획서는 바닥의 케이블이었고 손의 역할이 정해지지 않았다.
- 결정
  - 케이블은 책상 위에 둔다.
  - 손 A가 집어서 손 B에게 건넨다. 넘겨줄 때 방향을 일부 맞춘다.
  - 손 B가 정밀 정렬과 삽입을 한다. 손 A는 이후 보드 지지 동작을 한다(실제 하중 지지는 아님).
  - 좌/우는 `insert_hand` config로 둔다(값은 [결정 필요]).
  - RL 구간은 핸드오버 후 손 B 정밀 정렬 시작부터 완전 체결까지다.
- 영향: `docs/00`, `docs/04`, 수집 절차

### ADR-002 동기 실행기 k=20 @30 Hz
- 2026-12-14 / 확정 / 사용자
- 배경: async 클라이언트는 가중평균, guard, 지연에 따른 skip 때문에 chunk 소비가 비결정적이다(`docs/02` §8 #2). 그래서 시연 a_base 사전계산과 맞출 수 없다.
- 결정
  - RL 학습, π0.5 단독 비교 평가, residual 포함 전체 작업에는 동기 실행기를 쓴다. chunk를 요청하고 20스텝 실행한 뒤 다시 요청하며, 블렌딩하지 않는다.
  - async 클라이언트는 π0.5 단독 전체 작업 확인에만 쓴다.
  - chunk를 요청하는 동안의 정지 시간을 측정해 기록한다.
- 영향: `docs/03`, `docs/06`, `docs/07` §4, `docs/10`

### ADR-003 residual 활성화 = 자동 규칙 = 단계 경계 정의
- 2026-12-14 / 확정 / 사용자
- 결정: 포트 접근 자세는 한 번 캘리브레이션한다. (B 그리퍼 닫힘) AND (A가 놓음) AND (B EE가 d 이내)이면 ON이고, 히스테리시스를 둔다. 같은 규칙을 `docs/04`의 정렬 시작 경계로 쓴다.
- 영향: `docs/04` §2-1, `executor/stage_detector`

### ADR-004 단계 경계 기록: 녹화 래퍼 + 키 입력 + QA
- 2026-12-14 / 확정 / 사용자
- 결정
  - rby1-lerobot은 고치지 않는다. 대신 `rby1_resfit` 래퍼에서 단계 키를 기록한다. 보조자가 키보드로 누른다(ADR-023).
  - 구현 방식은 ADR-026, 키 표는 `docs/05` §3-1.
  - QA에서 키로 남긴 경계와 자동 규칙의 경계를 비교하고, 15프레임보다 크게 차이 나면 표시한다.
- 영향: `docs/05` §3, §5

### ADR-005 openpi에 학습 config 등록
- 2026-12-14 / 확정(전체 FT와 LoRA 중 선택은 [결정 필요]) / 사용자 승인
- 배경: openpi에는 플러그인 방식으로 config를 등록하는 방법이 없다. `_CONFIGS` 목록에 추가해야 한다(`OP/src/openpi/training/config.py:614`).
- 결정: `pi05_rby1_connector`(전체 FT)와 `pi05_rby1_connector_lora`를 추가한다. diff는 `docs/02` §10에 있다.

### ADR-006 lerobot_conversion을 third_party에 clone
- 2026-12-14 / 확정 / 사용자 승인
- 결정: `third_party/lerobot_conversion`(commit 6b74d7f)으로 v3→v2.1 변환을 한다. 가상환경은 따로 쓴다(lerobot 버전이 다름).

### ADR-007 토크 로깅은 sidecar로
- 2026-12-14 / 확정 / Claude 제안(기본안)
- 배경: `use_torque=true`는 관측 feature에 토크를 추가한다(`LRR/rby1.py:246-248`). 그러면 π0.5 입력 16D와 어긋난다.
- 결정: Rby1 서브클래스에서 SDK 상태의 torque, current, gravity를 별도 파일로 기록한다.

### ADR-008 로봇 저역통과 5 Hz 유지
- 2026-12-14 / 확정 / 사용자
- 결정: 플러그인이 설정하는 cutoff 5 Hz(`LRR/rby1.py:421`)를 유지한다. 시연과 같은 동역학을 쓰기 위해서다. 로봇 DB 값은 바꾸지 않는다.

### ADR-009 명령 유지 시간 ~1 s
- 2026-12-14 / 확정 / 사용자 승인
- 결정: 600 s를 약 1 s로 줄인다. 조건은 hold > chunk 요청 최대 정지 시간이다. 만료 동작은 SDK 소스와 문서에 없어서([미확인]) 시험으로 확인한다(`docs/08` §3).

### ADR-010 시뮬레이터 미사용, mock 모드
- 2026-12-14 / 확정 / 사용자
- 결정
  - 시뮬레이터를 쓰지 않는다. sim compose도 만들지 않는다.
  - 로봇 없이 검증할 때는 녹화 데이터셋을 관측으로 재생하고 명령은 보내지 않는 `mock` 모드를 쓴다.
- 참고: 공식 sim 이미지 compose는 Model A(`rby1_sim/docker-compose.sim.yaml`)다.

### ADR-011 30 Hz
- 2026-12-14 / 확정 / 사용자
- 결정: 수집 fps, 실행 fps, RL 스텝을 모두 30 Hz로 맞춘다.

### ADR-012 F/T 센서 없음 → 관절 토크·전류
- 2026-12-14 / 확정 / 사용자
- 배경: Model M v1.2이고, URDF에 F/T 링크가 없다(`docs/02` §0 #5).
- 결정: 힘 한계는 관절 토크와 전류로 정한다. 시작 임계는 시연 토크 로그로 산출한다(`docs/08` §4).

### ADR-013 완전 체결 판정 = 깊이 표시선
- 2026-12-14 / 확정 / 사용자
- 결정: 래치가 없으므로 커넥터에 완전 삽입 깊이 표시선을 그린다. 운영자가 육안과 카메라로 확인하고 `1`/`0`을 누른다.

### ADR-014 시연 100 = 전체 80 + 정렬 전용 20, 단일 지시문
- 2026-12-14 / 확정 / 사용자
- 결정: 정렬 전용 20개는 정렬 시작 조건(리셋 절차)에서 시작한다. 그래야 π0.5가 리셋 분포를 학습한다. 지시문은 모든 시연에서 하나만 쓴다.

### ADR-015 머신 배치
- 2026-12-14 / 확정(VRAM 관련은 [결정 필요]) / 사용자
- 결정
  - π0.5 학습은 외부 GPU서버에서 한다.
  - π0.5 서빙, residual learner, actor 서버는 옆PC에서 한다.
  - 실행기와 녹화는 UPC에서 한다. 근거는 그리퍼, 리더암, 카메라 USB가 UPC에 연결되어 있다는 점이다 [추정].

### ADR-016 residual = 손 B EE Δx + DLS J⁺
- 2026-12-14 / 확정 / 사용자 승인(Step B 기본안)
- 결정
  - q_cmd_B = q_base_B + J⁺(q_base)·Δx이고, 다른 차원은 a_base를 그대로 쓴다.
  - Jacobian은 SDK `compute_body_jacobian`을 쓴다(`docs/07` §2).

### ADR-017 action_scale은 미터 단위
- 2026-12-14 / 확정(값은 [결정 필요]) / 사용자 승인
- 결정: ResFiT의 정규화 공간 값(0.1/0.2)을 옮기지 않는다. 시연과 base의 EE 오차 분포로 mm 단위 값을 정한다(`docs/07` §2).

### ADR-018 critic 행동 = 실행된 손 B 팔 관절 명령
- 2026-12-14 / 확정 / 사용자 승인
- 결정
  - critic에는 정규화한 q_cmd_B(7D)를 넣는다. 시연 전이에는 시연 행동을 쓴다.
  - actor 기울기는 저장된 J⁺를 거쳐 전달한다(`docs/07` §3).

### ADR-019 학습 코드 범위
- 2026-12-14 / 확정 / 사용자
- 현재 저장소의 통합 구현과 명시된 참고 구현만 사용한다.

### ADR-020 손 배치: 손 A = 오른손, 손 B = 왼손 (Q1)
- 2026-12-14 / 확정 / 사용자
- 결정
  - 오른손(손 A)이 책상 위 커넥터를 집어 왼손(손 B)에게 건넨다.
  - 왼손이 정밀 정렬과 삽입을 한다. 오른손은 이후 보드 지지 동작을 한다.
  - config는 `insert_hand: left`다(`rby1_resfit/configs/robot.yaml`, 주석 해제).
- 영향
  - 자동 규칙: B = 왼쪽 그리퍼(`left_gripper_0`), A = 오른쪽 그리퍼(`right_gripper_0`)
  - EE 링크: `ee_left`
  - residual 대상 관절: 16D 행동의 7:14(왼팔)
  - 손 B 손목 카메라: `left`

### ADR-021 언어 지시문 (Q2)
- 2026-12-14 / 확정 / 사용자
- 결정: 모든 시연, 평가, 실행에서 `"pick up the connector, hand it over to the other hand, and insert it into the port"` 하나만 쓴다.
- 이 값은 `rby1_resfit/configs/robot.yaml`의 `task_prompt`에 둔다. 녹화 래퍼는 `--dataset.single_task`가 이 값과 다르면 시작을 거부한다.

### ADR-022 position 모드 통일과 3중 힘 보호 (Q3)
- 2026-12-14 / 확정 / 사용자
- 배경: 임피던스 모드는 자유공간에서 흔들림이 크다. position 모드는 접촉할 때 순응하지 않고, F/T 센서도 없다.
- 결정
  - 시연과 실행 모두 position 모드(`use_impedance=false`, 공식 기본값)를 쓴다.
  - 힘 보호는 세 가지로 한다(`docs/08` §4).
    1. 관절 토크·전류 감시 임계
    2. 포트 근처 속도 제한
    3. residual 크기 제한
  - 임계값은 파일럿 로그로 시작값을 정한다. 최종값은 [결정 필요]이고 승인이 필요하다.

### ADR-023 단계 키 입력 = 보조자 키보드 (Q4)
- 2026-12-14 / 확정 / 사용자
- 결정: 보조자가 녹화 래퍼를 실행한 터미널(ssh)에서 키를 누른다. 풋스위치는 쓰지 않는다.

### ADR-024 Claude 실행 범위 (Q13)
- 2026-12-14 / 확정 / 사용자
- 결정
  - 로봇에 접속하지 않는 `mock` 모드(데이터셋 재생 또는 합성 관측, 명령 미전송)는 Claude가 직접 실행할 수 있다.
  - 로봇에 접속하는 모든 모드(`dry`, `base_only`, `real`, 녹화, 텔레옵)는 Claude가 명령만 제시하고, 사용자가 실행한다.

### ADR-025 레포 경로 통일 (Q14)
- 2026-12-14 / 확정 / 사용자
- 개발 PC에서는 저장소의 실제 경로를 사용한다. UPC와 서버 예시는 `~/rb`를 사용하며 `HF_LEROBOT_HOME`에 LeRobot 기본 경로(`~/.cache/huggingface/lerobot`)를 명시한다.

### ADR-026 녹화 래퍼 구현 방식: 같은 프로세스 안의 런타임 래핑
- 2026-12-14 / 확정 / Claude 제안(ADR-004 구현)
- 배경: 단계 키와 토크·전류를 녹화 프레임에 정확히 맞춰 남겨야 한다. lerobot과 rby1-lerobot은 고치지 않는다.
- 결정: `python -m rby1_resfit.data.record_with_stages`가 아래 래핑을 설치한 뒤 lerobot의 `lerobot_record.main()`을 그대로 호출한다.
  1. 로봇: `make_robot_from_config`를 감싸 `Rby1` 대신 서브클래스 `RecordingRby1`을 만든다.
     - `_read_ee_observation(obs, state)`를 재정의해, 관측에 쓰인 **같은 state 객체**에서 양팔 토크·전류를 잡는다(`LRR/rby1.py:538,550`).
     - gRPC 호출이 추가되지 않는다.
     - feature와 `robot_type`은 바뀌지 않는다.
  2. 데이터셋: `LeRobotDataset.add_frame`, `save_episode`, `clear_episode_buffer`를 감싸 프레임 인덱스를 센다. 에피소드마다 JSON과 npz를 쓴다.
  3. 키: `init_keyboard_listener`를 감싸 lerobot의 `events` dict를 공유한다. stdin 키 리스너가 단계 키와 함께 종료, 재녹화, 중단 키도 처리한다. 그래서 ssh(headless)에서도 동작한다.
- 버리는 대안
  - lerobot 파일 수정: 공식 레포 수정 금지
  - 별도 키 프로세스에서 벽시계 시각으로 맞추기: 데이터셋 timestamp는 frame_index/fps라는 공칭값이라, 루프가 느려지면 어긋난다
  - `get_state` 추가 호출: 지연이 늘어난다
  - `use_torque`: 관측 차원이 바뀐다
- 근거: lerobot 0.5.1, 0.6.1, 0.7.1의 record 루프가 같은 구조임을 확인했다(`docs/05` §3-1).

### ADR-027 왼손 최초 파지와 재전달
- 2026-12-14. 동작 순서와 지시문은 ADR-001, 020, 021의 일부를 갱신한다. 왼손으로 먼저 집고 오른손이 헤드를 잡아 방향을 맞추며 왼손에 다시 전달한다. 오른손은 보드를 지지하고 왼손은 포트 정렬과 삽입을 수행한다.
- 지시문 원본은 `rby1_resfit/configs/robot.yaml`이다. 정렬 전용은 재전달 이후부터 시작한다.
- 2026-12-15 사용자 확정(ADR-035).

### ADR-028 learner는 옆PC GPU에서만 실행
- 2026-12-14 / 확정 / 사용자
- 결정: `rl.learner_service`는 옆PC GPU에서 돈다. CUDA가 없거나 `--device`가 cuda가 아니면 경고를 출력하고 실행을 거부한다(종료 코드 2). CPU 대체 실행은 없다.
- 실행기 쪽 actor 추론: UPC 실행기 프로세스 안에서 actor 스냅숏을 읽어 추론한다(Claude 구현안, Q7 참고). 통합본의 `dry`는 actor를 읽지 않는다(ADR-039). UPC actor 추론 시간을 어느 단계 기록으로 확인할지는 [결정 필요](Q7).
- 2026-12-15 사용자 확정: actor는 매 에피소드 갱신한다. learner가 끝나지 않았으면 직전 스냅숏으로 다음 시도를 한다(ADR-029, `executor/exchange.py` `receive(max_lag=1)`).

### ADR-029 learner 지연 1 에피소드 허용과 사이클 로그
- 2026-12-14 / 확정 / 사용자
- 결정
  - learner가 리셋보다 오래 걸리면 다음 시도는 직전 스냅숏으로 시작한다. 실행기는 "완료 시도 수 − 1" 이상을 반영한 스냅숏을 쓰고, 더 늦으면 기다린다.
  - 에피소드별 사이클 시간(시도 / 리셋 / learner)을 남긴다. [UPC] `cycle_log.jsonl`, [옆PC] `learner_log.jsonl`(`docs/07` §7).

### ADR-030 체크포인트 보존
- 2026-12-14 / 확정 / 사용자
- 결정: 최신 3개 + 25 에피소드마다 1개 + eval 최고 1개를 남기고 나머지는 자동 삭제한다(`rl/retention.py`). eval 최고는 `eval_scores.json`의 성공률 최고, 같으면 나중 것이다.
- 근거: 체크포인트가 개당 약 213 MB라 200 에피소드면 약 43 GB다.

### ADR-031 회전 residual은 config 플래그, 기본 꺼짐
- 2026-12-14 / 확정(한계값은 [결정 필요]) / 사용자
- 결정: 손목 각도 보정 1~2축을 `rotation_axes`/`rotation_scale`로 추가했다(`docs/07` §2-1). 기본은 꺼짐이다. 켤지는 12/18 π0.5 평가의 F3 원인 비율을 보고 정한다(Q16).

### ADR-032 실장비 실행기 구조와 단계 강제
- 2026-12-14 / 확정 / 사용자 요구, 구현은 Claude. 2026-12-15 통합에서 정지(ADR-036), 단계(ADR-039), 전체 작업 실행(ADR-043)이 바뀌었다
- 결정
  - 안전 값은 `configs/safety.yaml` 한 파일에 둔다. null이 있으면 실행을 거부하고, 명령 단계는 승인자·날짜도 요구한다.
  - 명령 유지는 `HoldRby1`(hold 1 s, ADR-009)로 한다. 정지는 측정 자세 유지 명령이며 `disconnect`를 쓰지 않는다.
  - 단계는 dry → base_only → zero → train 순서다. eval과 ab는 zero 뒤에 연다. 앞 단계 통과 기록(같은 safety digest, 보정, π0.5 체크포인트, mock 여부)이 없으면 거부한다(`docs/08` §0).
  - 보정을 켠 전체 작업 실시간 실행은 12/22 이후로 미룬다. 지금 실행기는 정렬~삽입 구간만 다룬다.
- Claude가 정한 세부: dry는 정렬 자세를 만들 수 없어 자세에 따라 달라지는 거부는 통과를 막지 않는다. F8은 운영자가 바꾸거나 `x`로 뺄 수 없다. zero 기본 횟수는 `docs/11`의 10회다.

### ADR-033 시도 사이 리셋 키 `t`
- 2026-12-14 / 제안 / Claude. 2026-12-15 사용자 확정(ADR-038). 리셋 동작은 ADR-038이 대체한다
- 내용: `t` = 포트 −z로 천천히 후퇴(세 각도 유지, 안전 검사) → 공식 ready 자세 → 리더암을 같은 자세로 맞춤(`reset_*_arm_on_record`) → 텔레옵. 리더 그리퍼는 로봇 그리퍼 명령값과 0.15 안으로 맞춰야 이어받는다. 후퇴 거리·속도, ready 시간은 safety.yaml `reset`이다([결정 필요]).
- 이유: 그리퍼가 연결할 때 호밍하고 `disconnect`에서 전원이 꺼지므로, 시도마다 프로세스를 끄고 켜며 리셋할 수 없다.
- 사용자가 원하지 않으면 뺀다(Q17). 빼면 리셋 방법을 따로 정해야 한다.

### ADR-034 deadman 장치 없음 (Q10)
- 2026-12-14 / 확정 / 사용자. review-fixes 브랜치의 ADR-027을 통합하면서 번호를 바꿨다(feature 브랜치의 ADR-027 "왼손 최초 파지와 재전달"과 번호가 겹쳤다).
- 지속 입력 deadman 장치는 쓰지 않는다. 보조자가 하드웨어 EMO를 손에 들고 대기하고, 소프트웨어 정지는 `s` 키다. 시도 시작은 `r`이다.

### ADR-035 작업 순서와 지시문 확정 (ADR-027 확정, ADR-001·020·021 일부 대체)
- 2026-12-15 / 확정 / 사용자
- **확정 순서: 왼손이 책상 위 커넥터를 집고 → 오른손으로 넘기고(오른손이 헤드를 잡고 왼손이 놓음) → 방향을 맞추며 다시 왼손으로 넘긴 뒤 왼손이 정렬·삽입한다(오른손은 보드 지지).**
- 지시문은 `rby1_resfit/configs/robot.yaml`의 `task_prompt` 하나다: `Pick up the connector with your left hand, grasp its head with your right hand, align it as you pass it back to your left hand, then support the board with your right hand while inserting the connector into the port with your left hand.`
- residual 대상은 그대로 왼팔 7관절이다(삽입 손 = 왼손, `insert_hand: left`).
- 교차검증 사양(`docs/crossval/GEMINI_CROSSVAL.md` §2)의 작업 순서 줄과 지시문 줄을 이 결정에 맞춰 고쳤다. 다른 줄은 바꾸지 않았다.
- 이전 지시문으로 녹화한 데이터는 변환 단계에서 이 지시문으로 통일한다(ADR-042).

### ADR-036 소프트웨어 정지 = `cancel_control`
- 2026-12-15 / 확정 / 통합 판단(사용자 확인 사실 기반)
- 정지(운영자 `s`, 안전 한계 F8, 시도 중 예외, watchdog)는 모두 명령 스트림 취소와 `cancel_control()` 한 번이다. 측정 자세 hold 명령을 주기적으로 다시 보내는 방식(review-fixes `HoldRby1.hold_here`, `keep_holding`)은 쓰지 않는다.
- 근거
  1. `cancel_control` 이후 팔 힘이 빠지지 않는다(사용자 확인, 2026-12-15). `docs/08` §3 표를 갱신했다.
  2. 공식 플러그인도 다른 제어를 끊을 때 `cancel_control` → `wait_for_control_ready` → 새 command stream을 쓴다(`rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:492-520`). 정지 뒤 재개 경로가 공식 코드에 있다.
  3. 호출 한 번이고 성공 여부를 bool로 돌려준다(`rby1-sdk/include/rby1-sdk/robot.h:329`). 주기적 재전송이 필요 없으므로, 프로세스가 블로킹되거나 종료되면 정지 목표가 만료되는 문제(review-fixes 분석 B1, B4)가 생기지 않는다.
  4. 독립 watchdog 프로세스(ADR-037)도 자기 연결로 같은 호출을 한다. 정지 경로가 하나로 같다.
  5. 그리퍼는 별도 Dynamixel 버스(플러그인 그리퍼 스레드)로 움직이므로 `cancel_control`이 그리퍼 목표를 바꾸지 않는다 [추정: `rby1.py:373-378`의 그리퍼 연결 경로]. `disconnect()`는 그리퍼 전원을 끄므로 정지 경로에서 쓰지 않는다.
- 남은 확인: hold 만료 뒤 거동, `cancel_control` 뒤 control manager 상태와 그리퍼 거동은 `docs/08` §3 시험으로 확인한다.

### ADR-037 독립 watchdog 프로세스 채택
- 2026-12-15 / 확정 / 통합 판단
- feature 브랜치의 `safety/watchdog.py`를 쓴다. 실장비 시도마다 별도 프로세스(spawn)가 자기 SDK 연결로 5 ms마다 양팔 토크(중력 보상 후)·전류, 메인 프로세스 heartbeat(`max_pause`), 부모 프로세스 생존, 운영자 중단을 본다. 이상이면 `cancel_control`(ADR-036)을 부른다.
- 근거
  1. 사양이 "watchdog 상실"을 시스템 결함으로 정의한다. review-fixes의 `watchdog_active`는 같은 프로세스 안의 판정(연결, 키 터미널, hold 값)이어서 메인 프로세스가 멈추면 아무것도 하지 못한다.
  2. 토크·전류 감시 주기가 제어 루프(30 Hz)보다 짧다(200 Hz). 3중 힘 보호(ADR-022)의 토크·전류 항목을 제어 루프 지연과 무관하게 지킨다.
  3. 정지 동작이 ADR-036과 같다.
- 분류: watchdog이 측정한 부하 한계와 운영자 정지는 `Rejected`(첫 명령 이후면 F8)이고, watchdog 연결·heartbeat 상실은 `SystemFault`(x)다.

### ADR-038 리셋 키 `t` 유지와 리셋 명령 제한 (ADR-033 확정)
- 2026-12-15 / 확정 / 사용자
- `t` 리셋을 유지한다. 리셋 명령도 안전 검사를 통과해야 하고, **저속 관절공간 이동만** 허용한다.
- 구현: 후퇴 목표(포트 −z, J⁺로 한 번 계산한 관절 목표)와 ready 관절 자세(`safety.yaml` `reset.ready_q`)로 가는 관절공간 선형 보간만 보낸다. 스텝마다 관절 변화량이 `reset.max_joint_speed_rad_s / 30`을 넘지 않는다. 토르소·헤드를 움직이는 공식 `move_to_ready_pose`는 쓰지 않는다. 텔레옵 명령도 같은 리셋 검사를 거친다.
- 리셋 검사 항목: NaN·inf, 관측 신선도, 관절 한계, 스텝당 변화량(리셋 속도), 토크·전류, 추종 오차. 포트 작업공간 박스와 over_insertion은 정책 명령에만 적용한다(리셋은 포트 밖으로 나가는 동작이다).

### ADR-039 실행 단계: mock → dry → base_only → zero → train
- 2026-12-15 / 확정 / 사용자
- `mock`은 로봇에 접속하지 않는 별도 단계이고, 같은 코드(git 커밋)로 mock이 통과해야 dry를 열 수 있다.
- `dry`는 실로봇 읽기 전용이다(명령 미전송). 접속만으로 서보가 켜지고 그리퍼가 호밍되므로 `--real`과 `executor.allow_real: true`가 모두 있어야 접속한다.
- 단계 통과 기준(dry 관측 시간, base_only·zero 최소 유효 시도)은 `safety.yaml` `stages` 절에서만 읽는다. CLI 인자로 낮출 수 없다.

### ADR-040 시도 중 예상하지 못한 예외
- 2026-12-15 / 확정 / 사용자
- 안전 한계 위반(`Rejected`, 첫 명령 이후)은 F8로 저장한다.
- 그 밖의 예외(카메라·SDK 오류, 코드 오류 등)는 무효(x)다: 정지(ADR-036) → 기록(cycle_log, 예외 종류와 메시지) → 운영자 대기. 세션은 유지한다. 버퍼에 넣지 않는다.

### ADR-041 hold_time 1.0 고정과 단계 기준 위치
- 2026-12-15 / 확정 / 사용자
- `safety.yaml` `hold.hold_time_s: 1.0`. 로더는 1.0이 아니면 거부한다.
- 단계 통과 기준은 `safety.yaml` `stages`: dry 30 s, base_only 유효 10회, zero 유효 10회.

### ADR-042 공식 도구 우선과 녹화 데이터 호환
- 2026-12-15 / 확정 / 사용자
- 공식 스크립트·도구(openpi, LeRobot, lerobot_conversion, rby1-sdk 예제)를 먼저 쓴다. `rby1_resfit` 코드는 공식 도구로 안 되는 부분만 최소로 작성한다. norm stats는 openpi `scripts/compute_norm_stats.py`만 쓴다.
- 12/15 수집 데이터는 어느 브랜치의 녹화 래퍼로 녹화됐든 통합본의 QA·변환·시연 버퍼 생성이 읽는다. 지시문이 최종 지시문(ADR-035)과 다르면 v3→v2.1 변환 단계에서 최종 지시문으로 통일하고 원래 지시문을 `meta/resfit_selection.json`에 남긴다.

### ADR-043 브랜치 통합 구조
- 2026-12-15 / 확정 / 통합(사용자 승인한 `docs/merge/plan.md`)
- 근거와 컴포넌트별 채택은 `docs/merge/plan.md`에 있다.
- 통합 중 정한 세부(근거는 `docs/merge/plan.md` §1~§5)
  - 실행 진입점은 `executor.robot_run` 하나다: `mock-setup`, `mock`, `dry`, `base_only`, `zero`, `train`, `eval`, `ab`, `full`. feature 브랜치의 `executor.loop`와 `robot/live.py`는 옮기지 않았다.
  - 단계 기록 키: `mock`은 코드(git 커밋 + `rby1_resfit` 변경 해시)만, dry부터는 코드, safety.yaml digest, 포트 보정 ID, π0.5 체크포인트 ID, init.pt sha256, mock 여부. 통과는 증거 파일 sha256과 `safety.yaml` `stages` 기준을 다시 확인해야 인정된다. 형식이 맞지 않는 증거는 통과가 아니다. 사슬 단계를 다시 시작하면 그 뒤 통과가 취소된다.
  - watchdog(ADR-037)은 시도와 리셋마다 켜고 끈다.
  - 접속할 때 로봇 DB를 쓰지 않는다: `HoldRby1.configure()`는 저역통과 `joint_position_command.cutoff_frequency`를 읽어 5.0인지 확인만 하고, 다르면 시작하지 않는다(`set_parameter` 미사용).
  - 시도마다 front·left 영상(`tools/episode_logger.py`)을 남긴다. train·eval·ab는 시작 자세 목록(`tools/sample_starts.py`, `--catalogue`와 실측 허용 오차 4개)을 받고(실로봇 ab는 필수, ADR-044), 첫 명령 전에 수동 리셋 자세를 확인한다.
  - A/B는 `robot_run ab`가 `ab_assign` 계획 폴더의 `scores.csv`를 순서대로 채운다. 실험 설정에 묶이고(`evaluation_setup.json`), 재개할 때 앞선 결과를 `cycle_log.jsonl`과 대조한다. 판정자가 보는 메모에는 오류 문구를 쓰지 않는다(정책 정체 노출 방지).
  - learner 점수(`eval_scores.json`)는 실행기 `cycle_log.jsonl`의 eval 기록에서 만든다. mock과 전체 작업 기록은 점수에서 뺀다.
  - 검증: `python -m rby1_resfit.e2e <1..10|all>`가 완료 기준 1~10을 mock으로 돌리고, `./verify.sh`가 단위 테스트 다음에 전부 실행해 `docs/merge/verify_result.md`를 쓴다.
  - Claude가 정한 값(사용자가 원하면 뺀다): mock 운영자 대역(`MockDriver`)은 20회 시도 뒤 `q`, 리셋 검사의 스텝 비교 여유 1e-6 rad(float32 반올림). 텔레옵 스텝 한계는 ADR-047에서 `reset.teleop_step_rad`로 바뀌었다.

### ADR-044 지시문이 섞인 데이터와 실로봇 A/B 시작 자세
- 2026-12-15 / 확정 / 사용자
- 옛 지시문으로 녹화한 에피소드는 운영자가 실제 동작 순서를 기록한다: `python -m rby1_resfit.data.edit_stage_meta --meta-dir <DIR> --episode N --task-order final|legacy`. QA는 `final`이면 받아 변환 때 최종 지시문으로 통일하고, `legacy`(옛 순서)이거나 기록이 없으면 제외한다. 최종 지시문으로 녹화한 에피소드는 기록이 필요 없다.
- QA 결과(`qa_episodes` 출력과 `meta/resfit_selection.json`의 `episodes`)에 에피소드마다 상태, 녹화 지시문, `task_order`, 지시문 처리(`final` 또는 `unified to task_prompt`), 제외 사유를 남긴다.
- 실로봇 `robot_run ab`는 평가용 시작 자세 목록(`--catalogue`, `--start-tolerance`)이 없으면 접속 전에 거부한다. mock은 그대로 선택이다.
- Claude 구현 선택(사용자가 원하면 뺀다): 옛 지시문 에피소드에 순서 기록이 없으면 받지 않고 제외한다.

### ADR-045 git이 없는 UPC의 코드 버전
- 2026-12-15 / 대체 방법 준비 / 사용자 요청(UPC git 여부는 확인 중)
- git이 있으면 지금처럼 커밋 + `rby1_resfit` 변경 해시를 쓴다.
- git이 없으면 개발 PC에서 배포 전에 `python -m rby1_resfit.tools.deploy_stamp`로 `deploy_stamp.json`(커밋과 `rby1_resfit` 추적 파일의 sha256)을 만들어 함께 복사한다. `robot_run`은 파일을 다시 해시해 모두 같으면 커밋을, 바뀌었거나 새 `.py`가 있으면 `커밋+해시`를 단계 키로 쓴다. 둘 다 없으면 지금처럼 실행을 거부한다.
- Claude 구현 선택(사용자가 원하면 뺀다): 커밋하지 않은 변경이 있으면 스탬프를 만들지 않는다. 배포 후 파일 변경을 해시로 잡는다.

- 보충(Gemini 교차검증): 코드 버전 해시 범위를 `rby1_resfit`, `rby1-lerobot`, `third_party/lerobot/src`로 넓혔다(config yaml 제외. 설정은 단계 키의 `config` digest로 따로 묶는다).

### ADR-046 Gemini 교차검증 반영(2026-12-15)
- 2026-12-15 / 반영 / Claude(근거와 처리표: `docs/crossval/resolution.md`)
- 공식 ResFiT와 다르게 한 것:
  - 행동 정규화에 `[-1, 1]` clamp를 두지 않는다(`rl/learner.py` `_normalize_action`). 공식(`resfit_q_agent`)은 시뮬레이터 행동 범위에 맞춘 clamp다. 우리 정규화 범위는 성공 시연의 min/max여서, 범위 밖 명령에서 critic 입력이 뭉개지고 actor 기울기가 0이 된다. 관절 명령은 `clip_q`와 관절 한계로 이미 유계다.
  - π0.5 chunk의 그리퍼 채널을 `[0, 1]`로 자른다(`executor/pi05_client.py` `ChunkPolicy`). 플러그인이 송신 전에 같은 범위로 자르므로(`lerobot_robot_rby1/gripper.py:181`, `rby1.py:807-810`) `a_base`가 실제 명령과 같아진다.
- 실행 규칙:
  - 전체 작업 모드는 운영자의 성공 판정이 게이트 실패보다 우선한다. 게이트가 켜지지 않은 채 성공해도 성공으로 기록한다(`full.csv`의 `residual_on_step`은 빈칸).
  - 첫 명령 뒤 zero 검사 위반과 잘못된 residual은 F8 데이터가 아니라 무효(x)다. 명령을 보낸 뒤 전이를 남기기 전의 정지는 F8로 기록하되 전이는 없다.
- Claude 구현 선택(사용자가 원하면 뺀다):
  - safety.yaml 승인자의 자리표시자(mock, tbd, todo, placeholder, none, null, approver, `<…>`, `결정 필요`)를 거부하고, 승인일은 ISO 날짜만 받는다.
  - 녹화 리셋 구간에서 누른 `q`는 이미 내린 판정을 유지한다.
  - learner 교환의 ssh는 BatchMode, 접속 10 s 제한으로 돈다.

### ADR-047 Step 4 결정과 실기 진입 전 보강(2026-12-15)
- 2026-12-15 / 확정 / 사용자(값이 null인 항목은 미승인)
- **dry**: SDK `GetState`는 클라이언트 쪽 전원 검사 없이 gRPC로 읽는다(`rby1-sdk/src/robot.cpp:1456-1473`) [확인됨]. 서보 전원 없이 읽은 관절값이 유효한지는 [미확인]이고, 예제도 전원을 켠 뒤 읽는다(`rby1-sdk/examples/python/03_robot_state.py:28-32`). 플러그인 `connect`는 항상 전원·서보·제어 관리자·명령 스트림을 켜고 그리퍼 호밍을 한다(`rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:318-385`). 그래서 지금 방식을 유지하고 다음을 더한다.
  - `robot_run`은 접속 전에 "양손 그리퍼가 비어 있는가?"를 묻고 `y`가 아니면 시작하지 않는다(호밍이 쥔 물체를 놓거나 조인다).
  - dry에도 watchdog을 켠다. `s`를 누르면 watchdog 정지를 확인해 `watchdog_stop`에 남기고, `s` 없이 watchdog이 멈추면 dry는 실패다.
- **stages 최소값**: dry 30 s, base_only 10회, zero 10회. `safety.yaml`이 이보다 작으면 실로봇 시작을 거부한다(`safety/config.py` `STAGE_FLOORS`).
- **전체 작업 박스와 max_steps**: `safety.yaml` `full_task`(null). 값은 `pilot_report --port`의 8번(시연 전체 EE 범위 + 여유 1 cm/2 cm, max_steps = ceil(1.2 × p95 길이))으로 계산한다. null이면 실로봇 `full`을 거부한다.
- **1e-6과 텔레옵 스텝**: 1e-6은 리셋 보간 명령끼리의 증분 비교라 float 여유로 둔다. 텔레옵 스텝은 첫 비교가 측정 관절값이라 측정 잡음이 들어가므로 `reset.teleop_step_rad`(null, [결정 필요], 상한 `limits.step`)를 쓴다.
- **noise_clip**: 공식 `stddev_clip 0.3`(`rlpd.py:102`)은 정규화 행동 공간 절대값이고 residual 최대는 `action_scale 0.1`(`residual_td3.py:97`)이다. 우리 단위(action_scale 대비)로 3.0. 공식과 우리 모두 사실상 자르지 않는다(`docs/07` §5).
- **지시문이 섞인 데이터**: 공식 변환기는 그대로 둔다. 변환기는 `total_tasks == 1`만 받으므로(`convert_v3_to_v2.py:155`) 옛 지시문 에피소드를 QA에서 빼는 경우에도 `rby1_resfit.data.unify_task`로 사본을 만든다(`docs/05` §6).
- **녹화 경로**: X의 녹화 경로는 실로봇에서 동작을 확인했다(사용자). 통합 때 바꾼 `RecordingRby1`의 configure(A-01)를 X와 같게 되돌렸다. 플러그인이 쓰는 저역통과 값은 프로젝트 값 5 Hz와 같다.
- Claude 구현 선택(사용자가 원하면 뺀다): 빈 그리퍼 확인 질문, dry watchdog 판정, `full_task` 박스의 여유값(정렬 박스와 같은 1 cm/2 cm), `unify_task`가 순서 기록 없는 옛 에피소드의 별도 JSON을 그대로 두어 제외를 유지하는 방식.

### ADR-048 탐색·target noise σ 0.5(2026-12-15)
- 2026-12-15 / 확정 / 사용자(recheck 2 S-10)
- `target_noise`와 `exploration_noise`를 0.25에서 0.5(action_scale 대비)로 바꾼다. 공식 σ 0.05(`residual_td3.py:67-68`)를 공식 action_scale 0.1(`residual_td3.py:97`)로 나눈 값이다. `noise_clip` 3.0(ADR-047)과 같은 환산이다.
- 값은 `configs/rl.yaml` 한 곳에 둔다. `exploration_noise`는 `target_noise`의 YAML anchor를 쓴다. 운영 경로(`rl/train.py` `prepare`)는 rl.yaml의 learner 키를 모두 넘긴다. `rl/learner.py`의 기본값은 테스트와 smoke용으로 같은 값을 둔다.
- 되돌리는 조건: 실로봇 초기 에피소드에서 F8이 잦으면 0.25로 되돌린다. learner 설정은 체크포인트에 묶여 재개가 거부되므로(`learner.py:465-467`), 되돌리면 init.pt를 다시 만들고 단계 사슬의 zero부터 다시 간다.

### ADR-049 녹화 세션 폴더에 날짜·시간, 처리 전 세션 병합(2026-12-15)
- 2026-12-15 / 확정 / 사용자
- 배경: 같은 `repo_id`/`root`로 녹화 래퍼를 다시 실행하면 기존 폴더 때문에 매번 거부됐다. 공식 `lerobot-record`는 새 데이터셋을 만들 때 `repo_id`에 `_YYYYMMDD_HHMMSS`를 붙인다(`third_party/lerobot/src/lerobot/configs/dataset.py:78-89`, 호출 `scripts/lerobot_record.py:462`). rby1-lerobot 자체에는 이런 코드가 없고 LeRobot의 동작이다.
- 결정: 래퍼가 `DatasetRecordConfig.stamp_repo_id()`를 그대로 호출해 같은 꼬리를 데이터셋 폴더와 별도 기록 폴더에 붙인다. 이어 녹화(`--resume=true`)는 받은 세션 폴더를 그대로 쓴다. 별도 JSON의 `repo_id`는 날짜 없는 값으로 둔다(변환기 `REPOS` 검사).
- 처리: 세션은 `data/merge_sessions.py`로 합친다. v3는 LeRobot 공식 `merge_datasets`가, 별도 기록은 같은 순서로 번호를 다시 매긴 사본이 맡는다. 이후 QA, `unify_task`, 변환, 사전 계산은 바꾸지 않고 합친 폴더에 쓴다(`docs/05` §6). 모의 검증은 e2e 1번.

### ADR-050 오른쪽 손목 카메라로 삽입 관찰 (2026-12-17)

- 왼손이 커넥터를 재파지한 뒤 오른손은 헤드를 놓고, 왼손이 삽입하는 동안 오른쪽 손목 카메라에 커넥터와 포트가 계속 보이도록 한다. 이 결정은 앞선 보드 지지 설명을 대체한다.
- 실제 동작이 이 순서와 일치한다고 확인한 시연만 새 지시문으로 통일한다. 기존 지시문은 original_task로 보존하고 task_order를 final로 표시한다. 성공 여부와 정렬 시점, 주기 검수 기준은 유지한다.
- 녹화, v2.1 변환, π0.5 학습·추론, 시연 버퍼 사전계산에 같은 지시문을 사용한다. 이전 지시문으로 만든 변환본과 시연 버퍼는 다시 생성한다.

### ADR-051 녹화·업로드·학습 경로를 공식 LeRobot과 맞춤 (2026-12-17)

- 2026-12-17 / 확정 / 사용자
- 배경: `feature/recording-review-fixes`로 87개를 수집해 `soominb/vlarl_real`에 올렸다. 래퍼가 Hub 기본값(업로드 끔, 비공개)과 자체 업로더(`hub_sessions.py`, 세션 체크섬 `session.json`)를 따로 두어 `lerobot-record`와 동작이 달랐다. 엄격 주기 QA는 UPC 루프(29.4~29.6 Hz)에서 86개 성공 중 30개만 받아, 학습 패키지가 87개용 예외를 코드에 고정했다.
- 결정:
  1. 데이터 형식은 유지한다: LeRobot v3 + 데이터셋 폴더 안 `resfit_meta/`(수집한 87개와 호환).
  2. 녹화 옵션 기본값·세션 시각·업로드는 `lerobot_record.record()`에 맡긴다. `push_to_hub=true`, `private=None`(개인 계정은 공개), 모의 녹화도 같다. `hub_sessions.py`와 `--stage.hub_layout`은 삭제한다. 업로드는 `LeRobotDataset.push_to_hub`, 다운로드는 `hf download`, 병합 업로드는 `merge_sessions --push_to_hub`(같은 함수)다. JSON의 `dataset_root`, `source_dataset_root`는 폴더 이름만 남긴다.
  3. QA 주기 검사는 경고(`timing_warning`)로 바꾼다. 판정 전 `q`로 끝난 시연은 영상 확인 후 `edit_stage_meta`로 판정하면(`outcome_source=manual`) 채택한다. 학습 패키지의 87개 전용 예외는 필요 없다.
  4. openpi 등록 config와 `connector_dataset.py` 검사는 유지하고, 나머지는 공식 `compute_norm_stats.py` → `train.py` → `zmq_policy_server.py` → `lerobot-robot-client --backend=pi05_zmq`를 따른다. 추론 `--task`는 `robot.yaml`의 `task_prompt`와 같아야 한다.
  5. `third_party/lerobot`의 카메라 변경을 되돌리고 `rby1_resfit/robot/camera_stamps.py`로 옮긴다(`docs/02` §10).
  6. 실장비 녹화에서 `--robot.*` 제어 방식·안전 한계 옵션은 받지 않는다(`docs/08` §7).
- 주의: 모의 녹화와 테스트도 기본으로 업로드하므로 `--dataset.push_to_hub=false`를 붙인다.
- 기록: `lerobot_version`은 실제로 불러온 LeRobot 소스의 `pyproject.toml` 버전을 쓴다(env.sh의 0.6.2). 설치된 wheel 버전(0.7.0 등)이 아니다.

## 2. 미결 질문

| # | 질문 | 담당 | 기한 | 관련 |
|---|---|---|---|---|
| ~~Q1~~ | `insert_hand` 좌/우 → **해결: 왼손 삽입**(ADR-020) | – | – | `docs/04` §1 |
| ~~Q2~~ | 언어 지시문 → **해결**(ADR-021) | – | – | `docs/05` §0 |
| ~~Q3~~ | 제어 모드 → **해결: position**(ADR-022) | – | – | `docs/08` §4 |
| ~~Q4~~ | 단계 키 입력 → **해결: 보조자 키보드**(ADR-023) | – | – | `docs/05` §3-1 |
| Q5 | 전체 FT와 LoRA 중 선택(GPU서버 VRAM) | 선임 | 12/16 | `docs/06` §1 |
| Q6 | 옆PC VRAM: π0.5 서버와 learner를 함께 돌릴 수 있는지(actor는 UPC로 옮김, ADR-028) | 선임 | 12/17 | `docs/07` §7 |
| Q7 | actor 추론 위치 → 구현안: UPC 실행기 안에서 스냅숏 추론(ADR-028). 갱신은 매 에피소드, 1 에피소드 지연 허용으로 확정(2026-12-15). 남은 것: 통합본 dry는 actor를 읽지 않으므로 UPC 추론 지연 확인 방법을 정한다 [결정 필요] | 나 | 12/17 | `docs/03` §2 |
| Q8 | 자동 규칙 수치(g, d, N), T_max, 시작 조건 오프셋. 후보는 `pilot_report` safety_candidates, 값은 safety.yaml `gate` | 나 | 12/16~17(시연 분포 확인 후) | `docs/04` |
| Q9 | action_scale, 안전 한계 수치 승인(safety.yaml `approved_by`) | 선임 | 12/18 | `docs/07` §5, `docs/08` §1 |
| ~~Q10~~ | deadman 방식 → **해결: 장치 없음. 보조자 EMO + `s` 키**(ADR-034) | – | – | `docs/08` §2 |
| Q11 | 평가 시행 수(π0.5 단독 10/20, A/B 30쌍, 전체 작업 10) | 선임 | 12/18 | `docs/06` §5, `docs/10` |
| Q12 | RL 에피소드 예산(200) | 나·선임 | 12/21 | `docs/07` §6 |
| ~~Q13~~ | Claude 실행 범위 → **해결: mock만 직접**(ADR-024) | – | – | `docs/08` §0 |
| ~~Q14~~ | 레포 경로 → **해결: `~/rb`**(ADR-025) | – | – | `docs/03` §1 |
| Q15 | 힘 보호 임계 최종값(토크·전류, 포트 근처 속도, residual 크기) | 선임 승인 | 12/18 | `docs/08` §4 |
| Q16 | 회전 residual을 켤지, 켠다면 축과 한계(rad) | 나·선임 | 12/18(π0.5 평가 F3 비율 확인 후) | `docs/07` §2-1, ADR-031 |
| ~~Q17~~ | 리셋 키 `t` → **해결: 유지. 저속 관절공간 이동만, 리셋도 안전 검사**(ADR-038) | – | – | ADR-033 |

## 3. 폐기된 접근

| 접근 | 폐기 이유 | 날짜 |
|---|---|---|
| RL에 async 클라이언트 사용 | chunk 소비가 비결정적이라 a_base 재현이 안 됨(ADR-002) | 2026-12-14 |
| 시뮬레이터 dry-run | 사용자 결정(ADR-010). 공식 compose도 Model A라 맞지 않음 | 2026-12-14 |
| F/T 기반 힘 한계 | Model M v1.2에 F/T가 없음(ADR-012) | 2026-12-14 |
| ResFiT action_scale 0.1/0.2를 그대로 사용 | 정규화 공간 값이라 단위가 다름(ADR-017) | 2026-12-14 |
| `use_torque=true`로 토크 기록 | 관측 차원이 바뀜(ADR-007) | 2026-12-14 |
| 임피던스 모드 | 자유공간 흔들림이 큼(ADR-022) | 2026-12-14 |
| 단계 키 USB 풋스위치 | 보조자 키보드로 결정(ADR-023) | 2026-12-14 |
| 로봇 DB cutoff 변경 | 시연과 동역학이 달라짐(ADR-008) | 2026-12-14 |
| ResFiT 공식 학습 스크립트를 그대로 실행 | sim 전용 단일 프로세스. actor/learner 분리와 실로봇 코드가 없음(`docs/02` §6-4) | 2026-12-14 |
