> 델타 검토 서브에이전트(2026-12-15)가 텍스트로 돌려준 보고서 원문이다. 하네스 정책 때문에 에이전트가 파일을 쓰지 못해 통합 담당이 그대로 저장했다. 대상: X `051fbb1..6632c14`. 스니펫은 개발 PC 임시 폴더(`X2_snippets/`)에 있다.

# X 6632c14 검토

## 0. 요약(5줄)
- 6632c14는 Y의 `learner_service`, `exchange`, `retention`, `capture_port_pairs`, `pilot_report`를 가져와 무결성 검사를 크게 보강했다. 새 `executor/stages.py`는 순서 사슬, 재실행 시 이후 통과 철회, 잠금이 Y보다 낫다. 그러나 통과 기준 횟수를 CLI가 정하고(`--max-steps 1`, `--attempts` 기본값 1), 손으로 쓴 JSONL 세 줄로도 train이 열린다[재현됨].
- F8 보존은 일부만 고쳐졌다. 이제 `result.json`에 `safety_stop` 증거가 남는다. 하지만 명령 쓰기 중이나 사후 관측 중에 watchdog 부하 한계나 `s`를 감지하면 여전히 SystemFault → x가 된다. 버퍼에서 빠지고 세션이 끝난다[재현됨]. B2(명령 minimum_time 1/30 s, 가속 ×1)는 그대로다.
- 녹화 형식: 세 래퍼(X 051fbb1, X 6632c14, Y a6cdec3)의 v3 feature, info, meta/episodes 열, 사이드카 파일명과 JSON 23키·NPZ 14키, 정렬 표시, 결과 라벨, 에피소드 번호가 모두 같다[재현됨]. 차이는 task 문자열(Y 기본 설정), 키 로그 어휘, `note` 세 가지뿐이다.
- 데이터를 깨는 차이는 task 하나다. X QA(두 커밋 모두)는 지시문을 repo `robot.yaml`과 비교한다. 그래서 Y 기본 설정으로 녹화한 시연은 전부 제외되고 변환, 사전계산, pilot_report가 실패한다[재현됨]. Y 래퍼를 X 지시문이 든 local config(`--stage.config`)로 돌리면 X QA와 변환을 그대로 통과한다[재현됨].
- 새 녹화 키(→/←/Esc)에 새 위험이 있다. SSH 지연으로 화살표 바이트가 20 ms 넘게 쪼개지면 Esc로 해석된다. 그러면 세션이 중단되고, 리셋 중이었다면 방금 `1`로 확정한 성공 시연이 aborted로 저장된다(이후 수정 불가)[재현됨]. 녹화가 끝나므로 플러그인 disconnect가 그리퍼 토크를 끈다. 문자 키 n/r/q를 쓰게 해야 한다.

## 1. 변경 범위
`git diff --stat 051fbb1 6632c14`: 31개 파일, +2578/−205. 공식 레포(`third_party`, `rby1-*`)와 `env.sh`, `verify.sh`는 바뀌지 않았다.
- **새 파일**
  - 실행: `executor/stages.py`(126), `executor/exchange.py`(233)
  - 학습: `rl/learner_service.py`(197), `rl/retention.py`(58)
  - 녹화: `data/recording_keys.py`(49)
  - 도구: `tools/capture_port_pairs.py`(284)
  - 테스트: `test_recording_keys.py`(8), `test_review_regressions.py`(7), `test_tools.py`(9)
  - 문서: `docs/16_integration.md`, `docs/recording_keys.md`
- **크게 바뀐 파일**
  - `tools/pilot_report.py`(+374, Y판에 X `safety.yaml` 스키마를 맞춤)
  - `executor/loop.py`(+148: zero 모드, `--learner`, `--stage-log`, 체크포인트 없는 base_only, `safety_stop`)
  - `rl/learner.py`(+160, 대부분 포맷팅. `actor_state_dict`/`from_actor_state`/`inference_only` 추가)
  - `rl/train.py`(`prepare`/`ingest` 분리)
  - `data/stage_recorder.py`(키 집합 축소, `note` 입력 제거)
  - `executor/episode_runner.py`(`zero_required`, `Invalidated`, `safety_stop` 래치)
  - `robot/live.py`(+14), `safety/watchdog.py`(운영자 중단은 status 2), `executor/operator_keys.py`(F8 고정)
- **바뀌지 않은 파일**: `qa_episodes.py`, `precompute_base_actions.py`, `stage_detector.py`, `checks.py`, `replay.py`, `ab_assign.py`

## 2. 이전 지적 처리 표
| ID | 내용 | 상태 | 근거 |
|---|---|---|---|
| S1·S2 | 작업 순서·지시문(ADR-027) | 사양 변경으로 해소 | `configs/robot.yaml:7`, `executor/stage_detector.py`는 변경 없음 |
| S3 | 단계 강제 없음 | **일부** | `executor/stages.py`를 추가했다. 순서는 dry → base_only → zero이고 train/eval/blind는 셋 모두 필요하다(`:17`, `:77-83`). 재실행하면 이후 통과가 철회된다(`:56-57`). 시작 시 passed=False를 먼저 기록하고(`:87`), 잠금이 있으며(`:74-75`), mock은 기록하지 않는다(`loop.py:215-216`). 남은 문제(N1): 기준 횟수가 CLI 값이고(`stages.py:125`, `loop.py:567,576`) JSONL 위조로 통과된다[재현됨 `stage_bypass.py`] |
| S4/B3 | learner 옆 PC, 1 에피소드 지연 | **고쳐짐(분리 학습 경로)** | `rl/learner_service.py`는 CUDA를 필수로 한다(`:37-43`, `:177`). `exchange.receive`는 `max_lag=1`이다(`exchange.py:156,204-205`, `loop.py:340-360`). 단일 PC 동기 CPU 경로도 남아 있다(`loop.py:155-172,506-521`, `torch.set_num_threads(1)` `:249`). 지연이 2 이상이면 120 s 뒤 TimeoutError로 세션이 끝난다(`exchange.py:156,206-207`) [재현됨 `test_review_regressions.py:162`] |
| S5/B4 | 보존 정책 | **일부** | `learner_service._publish` → `retention.prune`(최신 3 + 25마다 + eval 최고, run_id 필터)(`learner_service.py:142-146`, `retention.py:214-255`) [재현됨 `test_review_regressions.py:259`]. 단일 PC train은 여전히 시도마다 약 107 MB를 저장하고 지우지 않는다(`loop.py:506-521`) |
| S6/B1 | F8이 x로 버려짐 | **일부** | 증거는 남는다: `result.json`의 `safety_stop`(`loop.py:485-495`), evidence의 `safety_events`(`evaluation.py:23-25`), F8 고정(`operator_keys.py:22-23`), `Live.stop`의 `safety_stop`(`live.py:285-291`), 시도 중 x는 Invalidated(`live.py:203-204`). 그러나 쓰기 직후 watchdog 한계와 사후 관측 중의 한계·`s`는 여전히 SystemFault(`live.py:245-253,257-260`) → 재발생(`episode_runner.py:293-295`) → x로 처리되고 세션이 끝난다(`loop.py:466-468`). 블라인드 일정은 `summary.json`만 읽는다(`evaluation.py:51`). 예외 경로는 `summary.json`을 쓰지 않으므로(`loop.py:522`) 재개하면 그 시행을 다시 한다[정적 확인]. 스니펫 결과: after_send / during_read / 's' during observe → `SystemFault … safety_stop=True`, after_observe → `F8` 저장[재현됨 `s1_watchdog_trip.py`] |
| S7 | 녹화 시 플러그인 `configure()`가 DB에 씀 | 그대로 | `data/record_with_stages.py:270` → 플러그인 connect. `rby1_resfit` 안에 `set_parameter`는 없다 |
| S8 | 회전 플래그 없음 | 그대로 | actor 출력이 3차원이고 `rl.yaml`에 rotation 항목이 없다 |
| B2 | 명령 minimum_time과 가속이 시연과 다름 | **그대로** | `robot/live.py:39-50`(`minimum_time=PERIOD`, `get_limit_qddot_upper` ×1) |
| B5 | critic 행동 정규화 범위를 넓히지 않음 | 그대로 | `learner.py` 변경은 포맷팅뿐 |
| B6 | 첫 명령 전 Rejected로 세션 종료 | 그대로 | `episode_runner.py:298-300`, `loop.py:466-468` |
| B7 | 시연은 키, 온라인은 게이트에서 위상 시작 | 그대로 | `precompute_base_actions.py` 변경 없음 |
| B8 | 그리퍼 정규화에 `safety.yaml` 엔코더 값 사용 | 그대로 | `live.py:162-166` |
| B9 | latency_timer 미설정 | 그대로 | `live.py:63-81` |
| B10 | 검사 순서 | 그대로 | `checks.py` 변경 없음 |
| B11 | Alg1 docstring 없음 | 그대로 | 새 `ingest`에도 없다(`train.py`) |
| B12 | `residual_on`/`step` 필드 없음 | 그대로 | `replay.py` 변경 없음 |
| B13 | 하이퍼파라미터·상수 하드코딩 | 그대로, 추가됨 | 교환 timeout 120 s(`exchange.py:156`), 보존 정책(`learner_service.py:77`) |
| B14 | 문서와 코드 불일치 | 일부 | `docs/14,16`이 분리 learner를 설명한다. `docs/08`의 정지 절차·신선도 설명은 그대로 |
| B15 | fsync 없음 | 그대로 | `learner_service.py:46-49,126-128`, `train.py` save. `StageLog.record`만 fsync한다(`stages.py:66-67`) |
| B16 | 그리퍼 쓰기 실패를 알 수 없음 | 그대로 | `live.py:254` |
| B17 | A/B 배정에 SystemRandom | 그대로(의도된 설계) | `ab_assign.py` 변경 없음 |

## 3. 새 결함
| ID | 심각도 | 영역 | 위치 | 문제 | 근거 | 확인 수준 |
|---|---|---|---|---|---|---|
| N1 | P1 | F | `executor/stages.py:20-41,48-60,113-125`; `loop.py:223,567,576` | 통과 기준이 CLI 값이다. dry는 `--max-steps 1`(1샘플), base_only/zero는 `--attempts 1`(기본값)로 통과한다. base_only는 1스텝 실패(0)로도 통과한다. 로그는 평범한 JSONL이고 key(robot·site digest, port digest, π0.5 ID, endpoint)는 계산 가능한 값이라 세 줄을 써 넣으면 train이 열린다. `--stage-log`로 임의 파일을 지정할 수 있다 | `stage_bypass.py`: (a) 위조 3줄 → train 세션 열림, (b) 1샘플/1회/1회 → passes=[dry, base_only, zero]. 테스트 `test_dry_baseline_no_checkpoint_or_controller`도 `--max-steps 1`로 dry를 통과시킨다 | 재현됨 |
| N2 | P2 | H, F | `data/recording_keys.py:11-49`(LeRobot `TerminalKeyListener._parse` 상속, `third_party/lerobot/src/lerobot/utils/keyboard_input.py:225-234`의 20 ms 대기), `docs/recording_keys.md` 4단계(리셋 중 → 권장) | 화살표의 ESC와 `[C`가 20 ms 넘게 떨어져 도착하면 `esc`로 해석된다. 결과는 `stop_recording`과 현재 에피소드 aborted다. LeRobot은 리셋 뒤에 저장하므로(`lerobot_record.py:517-546`) 리셋 중 →가 쪼개지면 방금 `1`로 확정한 성공 시연이 aborted로 저장된다. aborted 시연은 `edit_stage_meta`로 되돌릴 수 없다(`edit_stage_meta.py:43`). 세션 종료 → `robot.disconnect()`(`lerobot_record.py:566`) → 그리퍼 토크 off, 툴 플랜지 0 V(`rby1-lerobot/.../rby1.py:401-413`, `gripper.py:74-84`) | `split_arrow.py`: 간격 0 ms → right, 50 ms → `stop_recording=True`, `outcome=aborted`. 리셋 중 50 ms → `saved outcome=aborted success=False`. disconnect는 소스 추적 | 재현됨(라벨), 정적 확인(disconnect) |
| N3 | P2 | H, J | `data/stage_recorder.py:27-31,222-258` ↔ X 051fbb1·Y `stage_recorder.py` on_key | 키 의미가 바뀌었다. `n`이 메모에서 다음(→)으로 바뀌었고 `e/u/f/h`는 삭제됐다. 두 래퍼나 안내서를 섞어 쓰면 시연을 잃는다. 구 래퍼에서 `n`을 누르면 메모 모드에 들어가 이어지는 `a`, `1`이 메모로 흡수된다(align=None, unreviewed). 새 래퍼에서 `e`는 무시되고 시간 초과로 끝난다. 성공으로 잘못 표시되는 경우는 없다 | `key_habits.py`: 구 래퍼 `n,a,1` → `note='a1', align=None, outcome=unreviewed` | 재현됨 |
| N4 | P2 | G, J | `loop.py:504-505`(시도 후 `exchange.sync`를 잡지 않음), `exchange.py:156,166-208` | rsync 실패나 learner 지연 120 s 초과가 세션 예외 종료로 이어진다. learning_starts 도달 에피소드는 critic warmup 5000회 + UTD 업데이트 + 전체 체크포인트 저장을 한 번에 처리하므로 120 s를 넘을 수 있다. Y는 sync 실패를 허용하고 정지 유지 상태로 무기한 기다렸다. 정지 후 팔 상태(`cancel_control`)는 [미확인] | 코드 경로 | 정적 확인(종료), 의심(120 s 초과) |
| N5 | P3 | D, J | `data/stage_recorder.py:176` ↔ `precompute_base_actions.py:117-121` | 6632c14 녹화는 `note`가 늘 ""다. 키와 자동 경계가 15프레임 넘게 어긋난 시연은 모두 녹화 뒤 `edit_stage_meta --note`를 해야 사전계산을 통과한다 | 코드 | 정적 확인 |
| N6 | P3 | F | `stages.py:113-120` | 단계 key에 RL 체크포인트(init.pt)가 없다. 한 init.pt로 zero를 통과한 뒤 다른 체크포인트로 train/eval/blind를 실행할 수 있다. 미학습 actor 검사(`loop.py:177-181`)는 zero 모드에서만 한다 | 코드 | 정적 확인 |
| N7 | P3 | J | `tools/record_pairs.py:32-38,67-71`, `capture_port_pairs.py:230-260` | 30 Hz 10샘플 사이에 SDK 상태 시각이 같으면 ValueError가 난다. 주 루프는 `Stationary`만 잡으므로 도구가 끝나고 모은 쌍을 잃는다. `record_pairs`는 검사에 실패하면 원본도 저장하지 않는다 | 코드 | 의심 |
| N8 | P3 | G | `learner_service.py:46-49,126-128` | `latest.json`, actor, 전체 체크포인트를 fsync 없이 rename한다. actor는 sha256으로 잡히지만 `latest.json`이 잘리면 실행기가 JSON 오류로 종료된다 | 코드 | 정적 확인 |

P0는 찾지 못했다. 명령 경로(`Live.step`만 SDK 쓰기), hold 1.0, 정지 경로(`cancel_control`)는 바뀌지 않았다.

## 4. Y에서 가져온 부분 비교
| 컴포넌트 | X 변경 | Y 원본 | 나은 쪽과 근거 |
|---|---|---|---|
| `capture_port_pairs` | 기본 `--config`가 `robot.local.yaml`이다. 매 샘플을 `record_pairs.sample`로 읽어 SDK 시각이 증가하지 않으면 거부한다. 메타데이터에서 address를 뺐다. `record_pairs.capture`도 `PairCapture`·`check_pairs`를 쓴다 | `robot.get_state().position`을 그대로 쓴다 | 오래된 상태를 걸러내므로 X가 약간 낫다. 대신 N7 위험이 생겼다. 테스트 4개는 같은 의도로 이식했다 |
| `pilot_report` | `safety_candidates` 키를 X `safety.yaml` 스키마(limits 14열, rule, residual)에 맞췄다. manifest와 port의 calibration_id가 다르면 거부한다 | Y `safety.yaml` 스키마(gate, `*_m`, 좌우 dict) | 기능은 같고 각자 자기 스키마에 맞다. 보정 불일치 검사 때문에 X가 약간 낫다. 통합할 때 스키마 하나를 골라야 한다 |
| `learner_service` | run_id(UUID) 바인딩과 새 폴더 강제, 스냅숏에 history·demo_hash·alignment_rule·setup·task·schedule 전체, `latest.json`에 sha256·run_id, 프로세스 잠금, 파일 순서 검사, 재시작 시 재게시 | 최소 스냅숏, 정체성·잠금 없음 | **X**. `test_service_exchange_restart_and_identity`로 확인했다[재현됨] |
| `retention` | run_id 필터, success ≤ valid 검증 | 같은 정책 | 정책은 같다(최신 3 + 25 + best). X가 다른 learner run의 점수를 배제한다 |
| `exchange` | 원격 경로 정규식, rsync `--`, run_id별 캐시 + sha256 검증, `binding.json` 롤백 감지, history 앞부분 대조, config·schedule·setup·task 일치 검사, max_lag 0/1, timeout 120 s, `publish_scores` 재구성 | 파일명만 보고 캐시한다(`Y exchange.py:65-67`). learner를 새 폴더로 재시작해도 같은 이름의 이전 actor를 조용히 다시 쓸 수 있다. 실패 시 재시도와 정지 유지 대기 | 무결성은 **X**, 견고성은 **Y**(N4) |
| Y V3(F8 → not_started) | X `collect`의 전송 후 Rejected는 시각과 관계없이 F8이다(`episode_runner.py:263-270` → 외부 `:298-301`). 같은 결함은 없다. 다만 `Live.step` 경로에서 F8 → x가 남았다(S6) | – | 형태는 다르고 효과(F8 손실)는 같다 [재현됨] |
| Y V4(단계 우회) | 있다(N1) | 있다 | 둘 다 [재현됨] |
| Y B1(rsync 중 정지 유지 끊김) | 해당 없음. X는 시도 사이에 hold를 재전송하지 않는다(`cancel_control`). 대신 교환 실패가 세션을 끝낸다(N4) | 있다 | – |
| Y B4(예외 시 기록 없이 종료) | 일부. `result.json`에 error·`safety_stop`을 쓴 뒤 다시 raise하고 프로세스가 끝난다. 운영자 대기와 F8 처리는 없다(`loop.py:466-495`) | 기록 없음 | X가 낫지만 규칙("정지 → F8 → 로그 → 대기")은 아직 지키지 못한다 |

## 5. 단계 강제 비교
| 항목 | X `executor/stages.py` | Y `robot_run.StageLog` |
|---|---|---|
| 순서 | dry → base_only → zero → train/eval/blind(셋 모두 필요). full-task base_only는 dry만 필요(`:77-83`) | 직전 단계만 확인한다(`REQUIRES`, `robot_run.py:48,73-79`) |
| 재실행 철회 | 있다. 같은 단계를 다시 시작하면 이후 통과가 무효다(`:56-57`, 시작 기록 `:87`) | 없다. 한 번 통과하면 영구다(`passed()`가 any) |
| 동시성·원자성 | flock + fsync(`:62-75`) | 없다 |
| 통과 기준 | dry: `count`샘플 모두 `check()` 통과. base_only/zero: 기록 수 == count, 결과 0/1, steps > 0, F8·`safety_stop` 없음. zero는 max_residual_q < 1e-6에 더해 전송 전 비트 동일(`episode_runner.py:205-206`)과 actor 출력층 0·updates 0(`loop.py:177-181`) | valid ≥ attempts, f8 == 0, system_faults == 0. zero는 1e-6 |
| CLI 약화 | 가능. dry는 `--max-steps`(기본 450), 나머지는 `--attempts` **기본 1** | 가능. `--seconds`(기본 30), `--attempts`(기본 10) |
| 로그 위조 | 가능[재현됨] | 가능[재현됨, Y 분석] |
| 로그 경로 | 기본 `run/stage_log.jsonl`, `--stage-log`로 변경 가능 | 기본 `runs/stage_log.jsonl`, `--stage-log`로 변경 가능 |
| mock이 실장비 단계를 열 수 있나 | 아니다. mock은 stage_session에 들어가지 않는다(`loop.py:215-216`) | 아니다. key에 mock 플래그가 있다(`robot_run.py:533-534`) |
| key 구성 | robot·site(allow_real 제외) digest, port digest, π0.5 ID, endpoint. RL 체크포인트는 없다(N6) | safety digest, calibration, π0.5 ID, mock |

결론: 구조(사슬, 철회, 잠금, zero 검사)는 X가 낫다. 기준값을 CLI가 정하고 위조가 가능한 점은 둘 다 같다. 기본 횟수는 X(1회)가 Y(10회)보다 약하다. plan.md Q8(기준을 `safety.yaml`로 옮기고 증거 파일 해시를 대조)이 여전히 필요하다.

## 6. 녹화 형식 호환성
세 래퍼로 mock 녹화를 각 3개 만들었다(성공, 실패, 시간 초과). 사이드카의 출처 필드만 실장비 값으로 바꿔(mock=false, m/1.2, repo_id=pilot) 서로의 QA, 변환, 사전계산에 넣었다. 실장비 경로도 세 래퍼 모두 같은 `RecordingRby1`을 쓰므로 출처 필드 외에는 차이가 없다.

| 항목 | X 051fbb1 | X 6632c14 | Y a6cdec3 | 깨지는 소비자(file:line) | 필요한 변환 |
|---|---|---|---|---|---|
| 데이터셋 info와 feature(v3.0, rby1, 30 Hz, action/state 16, 카메라 3, 인덱스 열) | 동일 | 동일 | 동일 | 없음[재현됨 `compare_formats.py`] | 없음 |
| meta/episodes parquet 열, 에피소드 번호(`dataset.num_episodes`, `record_with_stages.py:320`), resume 규칙 | 동일 | 동일 | 동일 | 없음 | 없음 |
| 사이드카 파일명 | `<root>_resfit_meta/episodes/episode_%06d.json`, `torque/episode_%06d.npz` | 동일 | 동일 | 없음 | 없음 |
| JSON 키(23개)와 NPZ 키(14개) | 동일 | 동일 | 동일 | 없음[재현됨] | 없음 |
| 정렬 표시 | `align_start_frame`(키를 누른 시점의 마지막 저장 프레임), `align_start_source` key/auto, `align_key_wall_time`. 실장비 align_only는 0(key). `u`로 취소 가능 | 같은 형식, `u` 없음 | X 051과 같음 | 없음 | 없음 |
| 결과 라벨 | success/failure/unreviewed/timeout/aborted + `success` bool. `f`는 끝내지 않고 실패 표시 | 같은 라벨, `f` 없음 | X 051과 같음 | 없음 | 없음 |
| **task 문자열** | ADR-027 긴 지시문. repo `robot.yaml`과 다른 local 지시문은 거부(`record_with_stages.py:345-346`) | 동일 | 기본은 §A 짧은 지시문(`configs/robot.yaml:7`). `--stage.config`의 task_prompt면 어떤 값이든 허용(`record_with_stages.py:132`) | X QA `qa_episodes.py:27-29,143,149-150`이 Y 기본 데이터를 전부 제외한다 → 변환 `convert_v3_to_v2.py:274-276`, 사전계산 `precompute_base_actions.py:95`, `pilot_report.py:477,485-487` 실패. QA를 통과시켜도 a_base 프롬프트(`precompute:27`)가 온라인 프롬프트(`loop.py:137,189`)와 다르고 체크포인트 task 검사(`loop.py:150`)에서 거부된다. Y QA는 세 형식 모두 받는다[재현됨 `cross_qa.py`, `precompute_check.py`] | 권장: Y 래퍼로 녹화하면 X 지시문이 든 local yaml을 `--stage.config`로 주고 `--dataset.single_task`도 같게 한다. 이렇게 하면 X QA와 변환을 통과한다[재현됨 `y_newprompt`]. 이미 짧은 지시문으로 녹화했다면 사이드카 `task`, v3 `meta/tasks.parquet`, `meta/episodes` tasks 열을 함께 바꿔야 한다(QA `:155`가 일치를 요구). 또는 QA·변환에 비파괴 별칭을 두고 사전계산 프롬프트는 config에서 읽게 한다 |
| 키 로그 `keys[].key` 어휘 | a,u,0,1,f,e,r,q,h,n(`n`=메모) | a,0,1,q(Esc/q/Q),right,left,n/N(=다음),r/R | X 051과 같음 | 없음. 소비자는 `q`만 본다(`qa_episodes.py:42-46`, `edit_stage_meta.py:43`) | 없음. 운영자 혼용 위험은 N3 |
| `note` | 녹화 중 `n` 메모 가능 | 항상 ""(`stage_recorder.py:176`) | X 051과 같음 | 사전계산 경계 불일치 검사(`:117-121`)에서 6632c14 데이터는 사후 `--note`가 필요 | `edit_stage_meta --note` |
| `lerobot_version`, `rb_git_rev` | 정보용 | `TerminalKeyListener`가 있는 LeRobot이 필요하다(`recording_keys.py:8`) → `env.sh`의 0.6.2 | 다른 LeRobot에서도 동작 | 다른 LeRobot v3 writer의 출력 차이는 [미확인] | `env.sh`를 강제한다 |
| (하류) 사전계산 manifest | `alignment_rule` 있음 | 동일 | `rotation_axes`만 있음 | X train/실행기가 alignment_rule을 요구한다(`loop.py:152-155`) | 통합본 사전계산으로 다시 계산한다 |

## 7. 컴포넌트 상태 갱신
| # | 컴포넌트 | 이전(051fbb1) | 현재(6632c14) | 근거 |
|---|---|---|---|---|
| 1 | 녹화 래퍼 | 완성 | 완성 | 키 처리를 LeRobot TerminalKeyListener로 교체했다. 형식은 그대로다[재현됨]. N2, N3 |
| 2 | QA | 완성 | 완성 | 코드 변경 없음. 지시문 검사가 Y 기본 데이터를 제외한다(§6) |
| 3 | v3→v2.1 변환 | 완성 | 완성 | 변경 없음[재현됨] |
| 4 | openpi config | 완성 | 완성 | 변경 없음 |
| 5 | 서빙 | 완성 | 완성 | 변경 없음 |
| 6 | 동기 실행기 | 완성 | 완성 | `zero_required`, Invalidated, `safety_stop` 래치 |
| 7 | 게이트·단계 판정 | 부분 | **완성** | 코드는 그대로다. ADR-027 확정으로 S2가 해소됐다 |
| 8 | 포트 보정 | 완성 | 완성 | `capture_port_pairs`와 테스트 4개 추가 |
| 9 | 시연 a_base 사전계산 | 완성 | 완성 | 변경 없음[재현됨] |
| 10 | residual 합성 | 완성 | 완성 | 회전 플래그는 여전히 없다(S8) |
| 11 | 학습기·버퍼·재개 | 완성 | 완성 | `prepare`/`ingest`, actor 스냅숏 |
| 12 | 실장비 어댑터 | 부분 | 부분 | B2, B8, B9가 그대로다. `Live` 직접 테스트는 EndAttempt 경로뿐이다 |
| 13 | 운영자 키 | 완성 | 완성 | F8 고정, `finish(stopped)` |
| 14 | 실행 CLI | 완성 | 완성 | zero, `--learner`, `--stage-log`, `--checkpoint-id` |
| 15 | 안전 | 부분 | 부분 | 단계 강제는 생겼지만 우회 가능하다(N1). F8 → x가 남았다(S6) |
| 16 | live evaluation | 부분 | **완성(mock)** | 사양 변경으로 S2 해소. 실장비는 미검증 |
| 17 | A/B 평가 | 완성 | 완성 | evidence에 `safety_stop` 추가. 예외 시행 재시도는 남았다(S6) |
| 18 | 체크포인트 관리 | 부분 | **완성(분리 학습 경로)** | retention과 learner_service. 단일 PC 경로는 보존 정책이 없다 |
| 19 | 로그 | 완성 | 완성 | `result.json`의 `safety_stop`·error, stage_log, learner_log, `eval_scores.json`. git 해시는 여전히 체크포인트에만 남는다 |

## 8. 새 테스트 요약
테스트는 모두 89개이고 통과한다(`verifyX2.log`). 내가 직접 4개 모듈 35개를 다시 돌렸고 모두 통과했다[재현됨].
- **`test_recording_keys.py`(8)**: 실제 pty를 쓴다. CSI·SS3 →로 구간 종료와 리셋 단축, 터미널 복구, ←로 표시를 버리고 재녹화, Esc로 중단·aborted·키 로그 `q`, 삭제된 키(u/f/m/h/e)는 효과 없음, `a` 재입력 시 경계 덮어쓰기, `0`으로 실패 종료, n/N/r/R/q/Q 별칭, 입력 EOF 시 중단을 확인한다.
- **`test_review_regressions.py`(7)**:
  - 운영자 F8이 이후 키에 덮이지 않는다(0s → F8, sx → F8, 0q → x). 결정 후 `Live.step`은 전송하지 않는다.
  - 과부하 F8은 이후 x/q 입력에도 유지된다.
  - zero 모드는 전송 전에 비0 제안을 거부한다(전송 0회).
  - StageLog 사슬: 실패한 재시도는 이후 단계를 철회하고, 예외도 dry를 철회한다.
  - dry는 RL 체크포인트 없이 `--max-steps 1`로 통과하고 Live를 만들지 않는다. 결과가 없는 base_only는 실패한다. attempts 0은 거부한다.
  - Service + Exchange: run 바인딩, 손상된 캐시 복구, 다른 learner run 거부, run_id별 `publish_scores`와 best 선택, 지연 1 허용과 지연 0 timeout, 재시작 후 done 수 복원, 온라인 파일이 바뀌면 history 불일치로 거부.
  - 보존 집합 계산과 CUDA 강제.
- **`test_tools.py`(9)**: Y에서 이식했다. 포트 도구는 읽기 호출만 하는지(소스 검사와 stub), a/i/u/w/q 키, 움직이는 팔 거부, 저장·검사를 본다. pilot_report는 settled/midpoint, 그립·모션·포트 기하 후보, 후보 키가 X `safety.yaml` 섹션(limits/rule/residual)의 부분집합인지를 본다.
- **`test_record_safety.py`**: 키 시퀀스만 새 키(e → n, ff1 → 01, u → a)로 바꿨다.
- **테스트가 없는 경우**: 실제 watchdog으로 쓰기 중 트립, 단계 기준의 하한, 분할 화살표, ssh rsync 실패와 120 s timeout 시 세션 동작, `learner_service.main`.

## 9. 확인하지 못한 것
- 실장비 동작은 확인하지 못했다. `cancel_control` 뒤 팔 자세, hold, watchdog SDK 연결, 실제 30 Hz가 해당한다. 접속 금지다.
- rsync·ssh의 실제 실패와 지연, GPU learner가 learning_starts 에피소드를 처리하는 시간이 120 s를 넘는지(N4)는 확인하지 못했다.
- UPC의 LeRobot 버전은 모른다. `TerminalKeyListener`가 있는지, `env.sh` 없이 구 래퍼로 녹화했을 때 v3 메타 형식이 같은지는 [미확인]이다.
- SSH에서 화살표가 실제로 얼마나 자주 쪼개지는지는 모른다. pty에서 50 ms 간격으로만 재현했다.
- A/B 예외 시행 재시도(S6)는 코드로만 추적했다. 실행하지 않았다.
- 사전계산 호환은 게이트를 프레임 19에서 강제로 켜고 확인했다. mock 궤적에는 재파지가 없어 실제 자동 경계는 계산하지 않았다.
- openpi 학습이나 norm stats는 변환 결과로 실행하지 않았다.

스니펫과 출력은 모두 `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/` 아래에 있다.
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/s1_watchdog_trip.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/stage_bypass.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/drive_record.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/compare_formats.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/cross_qa.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/precompute_check.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/key_habits.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/split_arrow.py`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/run_in.sh`
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/x051/`: 051fbb1의 `git archive`. worktree는 수정하지 않았다.
- `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/rec/`, `/tmp/claude-1000/s/937975204024/scratchpad/X2_snippets/cross/`: 녹화와 교차 검사 출력.
