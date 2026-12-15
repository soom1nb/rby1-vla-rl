# 09 운영 런북 (RL·평가 세션)

> 목적: 운영자 키 매핑, 에피소드 루프, 하루 작업 순서, 에피소드 로그 형식, 문제 해결 절차를 정한다.
> 실행기는 `python -m rby1_resfit.executor.robot_run`이다. mock으로만 검증했고 로봇에서는 아직 돌리지 않았다. 일상 검증 명령은 [통합 안내](../rby1_resfit/README.md)에 있다.

- 상태: 초안
- 마지막 수정: 2026-12-15(브랜치 통합 반영, ADR-034~043)

## 1. 키 매핑 (실행기, [UPC] ssh 터미널)

| 키 | 동작 | 언제 |
|---|---|---|
| `t` | 리셋: 포트 −z로 후퇴 → `safety.yaml` `reset.ready_q` 관절 자세 → 리더암을 같은 자세로 맞춤 → 텔레옵. 후퇴와 ready는 저속 관절공간 선형 이동만 하고 스텝마다 리셋 안전 검사를 거친다(ADR-038). 리더 그리퍼는 로봇 그리퍼 명령값과 0.15 안으로 맞춰야 이어받는다(커넥터 낙하 방지) | 시도 사이 |
| `r` | 시작 검사 후 에피소드 시작(텔레옵 중이면 그 자리에서 정지 후 시작) | 리셋 완료 후 |
| `1` | 성공. 완전 삽입 깊이 표시선이 포트 입구에 닿음(`docs/04` §4) | 에피소드 중이나 끝난 뒤 |
| `0` + 실패 코드 | 실패. 다음 입력으로 `2`~`8`(F2~F8, `docs/04` §5). 전체 작업(`full`)에서는 `0`(F0 집기 실패), `1`(F1 전달 실패)도 받는다 | 에피소드 중이나 끝난 뒤 |
| `x` | 무효. 시스템 오류나 운영자 실수. 버퍼에서 제외 | 언제든 |
| `s` | 즉시 소프트웨어 정지: 명령 스트림 취소 + `cancel_control`(`docs/08` §2, ADR-036). 첫 명령 이후면 F8. 리셋·텔레옵 중이면 그 자리에 멈추고 `t`를 기다린다 | 언제든 |
| `q` | 세션 종료. 현재 에피소드는 `x` 처리 후 종료. 키 터미널이 끊겨도 `q`와 같다. 실행기는 `disconnect`를 부르지 않지만 프로세스가 끝난 뒤 그리퍼 전원 상태는 [미확인]이므로, 끝내기 전에 커넥터를 내려놓는다 | 에피소드 사이 |
| `h` | 키 도움말 | 언제든 |

- 녹화(수집) 때는 다른 프로그램(녹화 래퍼)의 키를 쓴다: `a`/`1`/`0`/`→`·`n`/`←`·`r`/`q`([녹화 키 안내표](recording_keys.md), `docs/05` §3). 실행기 키와 같은 글자(`r`, `q`)도 그 프로그램 안에서만 쓰인다.
- `1`/`0`을 누르면 그 스텝에서 에피소드가 끝난다. 다음 정지 절차가 실행된다.
- `t` 리셋은 사용자가 유지로 확정했다(ADR-038). 실행기를 끄면 그리퍼 전원이 꺼지고 다시 켜면 호밍하므로 같은 프로세스 안에 둔다.
- 정지 장치: 보조자가 하드웨어 EMO를 손에 들고 대기한다. deadman 장치는 쓰지 않는다(ADR-034).
- 시도와 리셋 중에는 독립 watchdog 프로세스가 토크·전류, 실행기 heartbeat, 운영자 정지를 감시하고 이상이면 `cancel_control`을 부른다(ADR-037).
- 시도 중 예상하지 못한 예외(카메라·SDK·코드 오류)는 정지 → `x` 기록(예외 종류와 메시지) → 운영자 대기다. 세션은 유지된다(ADR-040).

학습기 응답을 기다리다 `s`를 누르면 시작 요청이 취소된다. 시도 중 입력한 `r`이나 `t`는 다음 시도에 전달되지 않는다. 다시 시작할 때는 정지 원인을 확인하고 대기 안내가 나온 뒤 새로 `r` 또는 `t`를 누른다. 리셋 중 텔레옵에서는 `r`로 시작할 수 있다.

같은 실행 폴더를 두 프로세스에서 동시에 열 수 없다. 공용 단계 로그를 쓰는 실행끼리도 겹칠 수 없다. 프로세스가 종료되면 파일 잠금은 풀린다. 남아 있는 잠금 파일을 삭제할 필요가 없다.

## 2. 에피소드 루프

```
(시작 자세 목록을 쓰면) 기준 시연의 에피소드·프레임 표시
 → [t] 리셋(후퇴 → ready → 리더 동기화 → 텔레옵으로 시작 조건 만들기, docs/04 §6)
 → [r] → 시작 검사(자동 규칙 3프레임 참, 안전 한계 안쪽, 목록이 있으면 기준 자세 허용 오차 안. 거짓이면 시작하지 않고 다시 리셋)
 → (train) learner 스냅숏 확인: 완료 시도 수 − 1 이상 반영되었는지. 아니면 대기
 → 30 Hz 루프:
      관측 → (20스텝마다) π0.5 chunk 요청 → actor 추론 → J⁺ 합성 → 안전 → 전송
      종료 조건: 1/0/x/s 키, 안전 정지, T_max, 자동 규칙 OFF
      (full: 재파지 게이트가 켜진 스텝부터 residual)
 → 정지(cancel_control) → 결과 확정 → 에피소드 파일 저장 → rsync → cycle_log 한 줄(영상 경로 포함) → 다음 리셋
```

- 결과 확정: 운영자 키가 자동 판정과 같으면 그대로 저장한다. 다르거나 없으면 `0`+코드 또는 `x`를 묻는다.
  - T_max에 도달하면 자동으로 `0`+F7이다. 운영자가 영상을 보고 `1`로 바꿀 수 있다(체결이 끝났는데 늦게 누른 경우).
  - 자동 실패(F2, F4)는 성공으로 바꿀 수 없다. F8은 바꿀 수도 `x`로 뺄 수도 없다.
- 시스템 오류(관측 지연, π0.5 시간 초과)는 `x`로 남기고 저장하지 않는다.

## 3. 하루 작업 순서

| 순서 | 할 일 | 기준 |
|---|---|---|
| 1 | `docs/11_schedule.md`의 오늘 항목과 `docs/worklog.md` 마지막 항목을 확인한다 | – |
| 2 | 체크리스트(`docs/08` §6) | 모두 통과 |
| 3 | 프로세스 시작: [옆PC] π0.5 서버 → learner(`rl.learner_service`, CUDA 필수), [UPC] 이 코드로 `mock` 단계가 통과했는지 확인한 뒤 실행기 `dry` | 핑 확인 |
| 4 | T_port 검증: 손 B를 캘리브레이션 자세로 보낸 뒤 육안 확인 | 어긋나면 재캘리브레이션(`docs/04` §2-2) |
| 5 | `dry` 30 s | `docs/08` §0 기준 |
| 6 | 세션 실행: 블록당 20 에피소드, 블록 사이에 10분 휴식과 커넥터 점검 | – |
| 7 | 종료: `q` → learner의 `actor/latest.json` 에피소드 수가 완료 시도 수와 같은지 확인 → 로그 백업 | – |
| 8 | worklog에 한 일 / 결정 / 다음 할 일을 기록한다 | – |

**로봇 미접속 검증**은 저장소 루트에서 `./verify.sh`를 실행한다. 단위 테스트, smoke, 완료 기준 1~10 mock 검사(`python -m rby1_resfit.e2e all`)를 돌리고 `docs/merge/verify_result.md`를 쓴다. 실행기 전체 흐름은 `robot_run mock-setup`과 `--mock`으로 로봇 없이 돌려 볼 수 있다([통합 안내](../rby1_resfit/README.md)).

**명령 예** (`<run>`은 run 폴더, `<id>`는 π0.5 서버 체크포인트 이름)

```bash
# [옆PC] cd ~/rb
python -m rby1_resfit.rl.learner_service --run ~/rb_runs/<run> --demos ~/rb_runs/<run>/demos --device cuda
# [UPC] cd ~/rb   (단계 순서를 어기면 실행기가 거부한다)
R="python -m rby1_resfit.executor.robot_run"
$R mock --run ~/rb_runs/mock          # 로봇 미접속. 이 코드 버전으로 한 번. dry를 연다. 다시 돌리면 뒤 단계 통과가 취소된다
C="--run $HOME/rb_runs/<run> --calibration calib/port.npz --init $HOME/rb_runs/<run>/init.pt --checkpoint-id <id>
   --pi05-host <옆PC IP> --config rby1_resfit/configs/robot.local.yaml --real"
S="--catalogue $HOME/rb_runs/<run>/train_starts.json --start-tolerance <m> <rad> <rad> <grip>"   # train·eval은 선택
$R dry $C
$R base_only $C
$R zero $C
$R train $C --learner <user>@<옆PC>:~/rb_runs/<run> $S
$R eval $C --learner <user>@<옆PC>:~/rb_runs/<run> $S
$R full $C --attempts 10                                       # π0.5 단독 전체 작업
$R full $C --attempts 10 --checkpoint <actor 스냅숏>            # residual 포함 전체 작업
$R ab $C --ab-dir <ab_assign plan 폴더> --checkpoint <actor 스냅숏> \
   --catalogue ~/rb_runs/<run>/eval_starts.json --start-tolerance <m> <rad> <rad> <grip>   # 실로봇 ab는 필수(ADR-044)
```

**UPC에 git이 없을 때**(ADR-045): 단계 기록 키에 코드 버전이 필요하다. 개발 PC에서 커밋한 뒤 배포 직전에 스탬프를 만들어 함께 복사한다. UPC에서 파일을 고치면 키가 바뀌어 앞 단계 통과가 다시 필요하다.

```bash
# [개발PC] cd ~/rby1-vla-rl
python -m rby1_resfit.tools.deploy_stamp      # deploy_stamp.json: 커밋과 rby1_resfit 파일 sha256
```

## 4. 에피소드 로그 형식

지금 실행기가 남기는 파일(`<run>/` 아래):

| 파일 | 내용 |
|---|---|
| `online/NNNNNN.npz` | train 시도 한 개(학습용). learner로 rsync한다 |
| `eval/base_only/`, `eval/zero/`, `eval/<스냅숏>/`, `ab/`, `full/base/`, `full/<스냅숏>/` | 평가·전체 작업 시도. 학습기는 받지 않는다 |
| `video/<폴더>_<이름>_<시각>/` | 시도마다 `front.mp4`, `left.mp4`, `frames.json`(프레임별 관측 시각과 누적 명령 수) |
| `cycle_log.jsonl` | 시도마다 결과, 실패 코드, F8 사유, 스텝 수, 시도·리셋·learner 대기 시간, 스냅숏, lag, 최대 residual, 시작·끝 자세 오차, 코드 버전, safety digest, 영상 경로, 시작 자세 ID와 오차 |
| `stages/<단계>_<시각>.jsonl` | mock·dry·base_only·zero 단계의 증거 기록(단계 기록이 sha256으로 묶는다) |
| `eval_scores.json`(learner) | 스냅숏별 eval 성공/유효 수. 실행기 `cycle_log.jsonl`의 eval 기록에서 만들고 mock과 전체 작업은 뺀다. 보존 정책이 최고값을 남긴다 |
| `<plan>/scores.csv`, `<plan>/video/`, `<plan>/evaluation_setup.json` | A/B. 실행기가 시행 순서대로 결과·영상 경로를 채운다. 판정자에게는 `scores.csv`와 `video/`만 준다. `ab_key.json`은 공개 전까지 숨긴다 |
| `runs/stage_log.jsonl`(저장소) | 단계별 통과 기록(코드, safety digest, 보정, π0.5, init.pt, mock 키와 증거 해시) |

아래는 현장 모니터링을 위해 더 확장할 형식이다(미구현).

| 파일 | 내용 |
|---|---|
| `meta.json` | episode_id, run_name, mode(warmup/rl/eval_A/eval_B/base_only), start_condition_id, result(1/0/x), fail_code, steps, weights_version 범위, π0.5 ckpt id, action_scale, 안전 파라미터 해시, 시작·종료 시각, 운영자 메모 |
| `steps.npz` | 스텝별 state(16), a_base(16), dx_res(3~4), a_exec(16), Jpinv(7×3), R(3×3), residual_on, chunk_idx, safety_flags(bitmask), τ_meas(26), τ_gravity(26), 타이밍(obs/res/send/stall ms) |
| `wrist_b_84.npz` | 84×84(학습용) 손목 영상 별도 파일 |
| `DONE` | 쓰기 완료 마커(learner는 이 파일이 있는 디렉토리만 읽는다) |

## 5. 문제 해결

| 증상 | 확인 | 조치 |
|---|---|---|
| π0.5 서버 응답 없음 | [옆PC] 프로세스, `:5555` 방화벽, GPU 메모리 | 서버 재시작. 현재 에피소드는 `x` |
| 정지 시간 p99 > 330 ms | `policy_timing.infer_ms`와 왕복 시간 비교 | learner가 GPU를 함께 쓰면 learner update 중에 일시정지하는 옵션 [결정 필요] |
| 30 Hz를 넘는 스텝이 많음 | 타이밍 로그에서 관측과 카메라 중 어디가 느린지 | 카메라 해상도는 바꾸지 않는다(시연과 같아야 함). 프로세스 우선순위와 USB 대역폭 점검 |
| 토크 오검출 반복 | 어느 관절, 어느 단계에서 생기는지 | 임계 재산출(`docs/08` §4). 승인 후 변경 |
| 리셋 후 시작 검사 실패 반복 | 자동 규칙 어느 항이 거짓인지 | 지그 위치, T_port, d_on 확인 |
| 성공률이 base보다 떨어짐 | residual 포화 비율, Q 발산(head 간 표준편차) | 50 에피소드 이상 하락하면 직전 체크포인트로 되돌리고 action_scale 축소를 검토한다(승인 필요) |
| 그리퍼가 응답하지 않음 | `/dev/rby1_gripper`, flange 전압 | 실행기 재시작. `disconnect()`를 쓰면 flange 전원이 꺼진다는 점에 주의(`docs/08` §2) |
| 컨트롤 매니저 fault | `get_control_manager_state` | 사용자가 `reset_fault_control_manager` 후 재시작(`SDK/python/robot.cpp:1059`) |
