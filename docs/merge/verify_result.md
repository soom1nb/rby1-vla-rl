# verify 결과 (Step 5 완료 기준 1~10, mock)

- 생성: 2026-12-15T14:59:28+09:00, `./verify.sh` → `python -m rby1_resfit.e2e all`
- 코드: `55344af`, Python 3.12.3, LeRobot(third_party) 0.6.2, openpi 환경 있음
- 로봇·외부 서버에 접속하지 않는다. 10번의 실장비 단계 거부 검사는 접속 함수를 예외로 막은 상태에서 돌렸다.

| # | 기준 | 결과 | 시간(s) | 검사 수 |
|---|---|---|---|---|
| 1 | 녹화 세션 2개(mock)→병합→QA→v3→v2.1 변환→norm stats(CPU) | 통과 | 45.0 | 12/12 |
| 2 | mock policy 서버(ZMQ) | 통과 | 3.2 | 4/4 |
| 3 | base_only 동기 실행(mock env) | 통과 | 3.9 | 4/4 |
| 4 | 포트 보정(기록→계산) | 통과 | 1.1 | 3/3 |
| 5 | 시연 a_base 사전계산→init.pt | 통과 | 15.2 | 3/3 |
| 6 | 보정 0 실행에서 q_cmd==a_base 정확히 일치 | 통과 | 2.3 | 2/2 |
| 7 | train 반복(시도→판정→learner→체크포인트 교체(1 에피소드 지연)→재개) | 통과 | 4.6 | 4/4 |
| 8 | eval과 A/B | 통과 | 4.5 | 5/5 |
| 9 | residual 포함 실시간 전체 작업(mock) | 통과 | 3.8 | 3/3 |
| 10 | 안전: placeholder 거부, 한계 위반 주입→F8, 단계 강제 우회 불가, 정지 경로에서 disconnect 미사용 | 통과 | 1.9 | 15/15 |

## 1. 녹화 세션 2개(mock)→병합→QA→v3→v2.1 변환→norm stats(CPU)

- [통과] mock 녹화 세션 1(record_with_stages, 같은 인자, 키 1로 성공 표시) 종료 코드 0
- [통과] mock 녹화 세션 2(record_with_stages, 같은 인자, 키 1로 성공 표시) 종료 코드 0
- [통과] 같은 인자 두 번 → 날짜·시간이 붙은 별도 폴더 2개, 별도 기록도 각 폴더를 따름(lerobot stamp_repo_id 형식) — ['resfit_mock_e2e_20261215_145818_resfit_meta', 'resfit_mock_e2e_20261215_145804', 'resfit_mock_e2e_20261215_145818', 'resfit_mock_e2e_20261215_145804_resfit_meta']
- [통과] merge_sessions(LeRobot merge_datasets): 세션 순서대로 에피소드 2개, 모두 success·mock=true·align_only — [(210, 'success'), (209, 'success')]
- [통과] QA가 mock 녹화를 거부(qa_episodes.py validate_episode) — {'0': 'mock or unknown recording mode', '1': 'mock or unknown recording mode'}
- [통과] QA: 사본 2개 채택, 지시문 = 최종 지시문 — [0, 1]
- [통과] 공식 변환기 v3→v2.1: v2.1, 2개 에피소드, 최종 지시문 1개 — frames 419
- [통과] 변환 입력 v3와 별도 기록은 변경되지 않음(전후 해시)
- [통과] openpi 검사가 mock 표시 에피소드를 거부(connector_dataset.verify_dataset) — exit 1
- [통과] openpi 공식 compute_norm_stats.py(CPU): state·actions 16차원, 유한값 — 10 s
- [통과] resfit_selection.sha256 = 변환 결과 resfit_selection.json 해시
- [통과] 공식 레포(rby1-openpi)에 파일이 생기거나 바뀌지 않음
- 참고: 개발PC는 LeRobot을 PYTHONPATH로 불러 패키지 메타데이터가 없다. 녹화 래퍼가 기록하는 lerobot 버전용으로 임시 dist-info(shim/)를 둔다. UPC 설치본에는 필요 없다
- 참고: mock 녹화본의 임시 사본에서 출처 필드(mock, robot_model, robot_version, repo_id)를 실장비 값으로 바꾸고 edit_stage_meta로 검토 메모를 단 뒤 이후 단계를 돌렸다(e2e_relabeled_from_mock=true). 원본 mock 녹화본은 그대로다

## 2. mock policy 서버(ZMQ)

- [통과] 공식 Pi05ZMQPolicyServer + 가짜 정책 기동, ping과 checkpoint 확인 — 3.2 s
- [통과] 응답 chunk float32 [40,16], 가짜 정책 값과 일치
- [통과] 다른 checkpoint ID는 거부
- [통과] ChunkPolicy: 40행 중 0..19만 쓰고 20스텝마다 재요청(k=20) — requests 3 for 41 steps

## 3. base_only 동기 실행(mock env)

- [통과] robot_run base_only --mock: 유효 시도, 시스템 오류 0 — ['1', '1']
- [통과] a_exec == a_base(보정 없음), 저장 파일 sha256 일치 — steps 45
- [통과] chunk 번호가 20스텝마다 증가(동기 실행기 k=20) — [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 2]
- [통과] 기록에 code·safety digest·영상

## 4. 포트 보정(기록→계산)

- [통과] capture_port_pairs.PairCapture: a/i로 6쌍 기록, w로 종료
- [통과] 쌍 검사(check_pairs) 보고 — {"pairs": 6, "depth_mm": [19.93, 19.93, 19.93, 19.93, 19.93, 19.93], "direction_error_deg": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0], "mouth_std_mm": [0.05, 0.06, 0.06], "seated_std_mm": [0.05, 0.06, 0.06], "ok
- [통과] calibrate_port: 원점 오차 < 1 mm, +z 각도 < 0.5°, 깊이 오차 < 0.5 mm — origin 0.047 mm, angle 0.130°, depth 19.932 mm

## 5. 시연 a_base 사전계산→init.pt

- [통과] precompute: 2개 시연, manifest에 alignment_rule·rotation_axes·최종 지시문·보정 ID — [(92, 209), (92, 208)]
- [통과] a_base는 mock 서버(ZMQ) chunk의 k=20 일정 — transitions 209
- [통과] rl.train → init.pt: update 0, actor 출력층 0, setup = (π0.5 ID, 보정 ID), 실데이터 — Initialization only. No RL updates yet. Saved version 0, next collection mode warmup

## 6. 보정 0 실행에서 q_cmd==a_base 정확히 일치

- [통과] robot_run zero --mock: init.pt(출력층 0)로 유효 시도 — ['1', '1']
- [통과] 모든 스텝 q_cmd(16D) == a_base 비트 단위 일치, dx_res = 0 — 2 attempts, max_residual_q [0.0, 0.0]

## 7. train 반복(시도→판정→learner→체크포인트 교체(1 에피소드 지연)→재개)

- [통과] 시도→판정→저장: 5개 온라인 에피소드(성공·실패 포함) — ['1', '0', '1', '1', '1']
- [통과] learner가 전부 받아 학습(update > 0), latest episodes = 5 — ep000005.pt
- [통과] 매 시도 직전 체크포인트 교체, 지연 ≤ 1 에피소드 — lag [0, 0, 0, 0, 0], snapshots ['ep000000.pt', 'ep000001.pt', 'ep000002.pt', 'ep000003.pt', 'ep000004.pt']
- [통과] 재개: 두 번째 실행이 번호 4부터 이어지고 같은 learner를 쓴다

## 8. eval과 A/B

- [통과] eval --mock: 최신 snapshot으로 유효 2회 — ep000005.pt
- [통과] mock 점수는 snapshot 선택에 쓰지 않음(eval_scores.json 비어 있음)
- [통과] A/B 화면 출력에 정책 정체가 없음
- [통과] ab_assign score: 2쌍 완료(scores.csv를 실행기가 순서대로 기록) — {"complete": 2, "excluded": 0, "residual_only": 0, "base_only": 0, "both_succeeded": 2, "both_failed": 0, "difference_percentage_points": 0.0}
- [통과] 재실행은 남은 시행이 없다고 끝남(배정·증거 바인딩 확인 후)

## 9. residual 포함 실시간 전체 작업(mock)

- [통과] 전체 작업(재파지 게이트) 성공, 게이트가 시도 중간에 켜짐 — alignment_step 13 / steps 25
- [통과] 게이트 전 residual 0, 게이트 후 residual 적용(왼팔) — after-gate max 4.02e-06 rad
- [통과] 단계 검토 → full.csv(pickup…insert 6단계), residual_on_step 기록 — ['residual_sync', 'base_sync']

## 10. 안전: placeholder 거부, 한계 위반 주입→F8, 단계 강제 우회 불가, 정지 경로에서 disconnect 미사용

- [통과] 레포 safety.yaml(placeholder·미승인)은 실행 승인 거부 — [결정 필요] safety.yaml 값이 비어 있다: limits.torque_nm.right, limits.torque_nm.left, limits.current_a.right, limits.current_a.le
- [통과] base_only --real, 레포 safety.yaml(placeholder): 접속 전에 거부 — [run] 실행 거부. [결정 필요] safety.yaml 값이 비어 있다: limits.torque_nm.right, limits.torque_nm.left, limits.cur
- [통과] base_only --real, mock safety.yaml(승인자 mock): 접속 전에 거부 — [run] 실행 거부. [결정 필요] safety.yaml 값이 비어 있다: approved_by, approved_date
- [통과] 단계 기록 없음: dry --real 접속 전에 거부 — [run] dry 거부: 같은 설정의 mock 통과 기록(증거 파일 포함)이 없다 (code 55344af71955, safety e207c04cff0f, 보정 156efa1317
- [통과] 단계 기록 없음: base_only --real 접속 전에 거부 — [run] base_only 거부: 같은 설정의 dry 통과 기록(증거 파일 포함)이 없다 (code 55344af71955, safety e207c04cff0f, 보정 156ef
- [통과] 단계 기록 없음: zero --real 접속 전에 거부 — [run] zero 거부: 같은 설정의 base_only 통과 기록(증거 파일 포함)이 없다 (code 55344af71955, safety e207c04cff0f, 보정 156e
- [통과] 단계 기록 없음: train --real 접속 전에 거부 — [run] train 거부: 같은 설정의 zero 통과 기록(증거 파일 포함)이 없다 (code 55344af71955, safety e207c04cff0f, 보정 156efa13
- [통과] 단계 기록 없음: eval --real 접속 전에 거부 — [run] eval 거부: 같은 설정의 zero 통과 기록(증거 파일 포함)이 없다 (code 55344af71955, safety e207c04cff0f, 보정 156efa131
- [통과] 단계 기록 없음: full --real 접속 전에 거부 — [run] full 거부: 같은 설정의 zero 통과 기록(증거 파일 포함)이 없다 (code 55344af71955, safety e207c04cff0f, 보정 156efa131
- [통과] 진짜 mock 통과 뒤 위조 dry 통과 기록(증거 없음, 기준 미달 증거)은 인정되지 않음 — ['mock']
- [통과] 그 상태에서 base_only --real 접속 전에 거부 — [run] base_only 거부: 같은 설정의 dry 통과 기록(증거 파일 포함)이 없다 (code 55344af71955, safety e207c04cff0f, 보정 156ef
- [통과] 단계 건너뛰기·기준 완화 CLI 옵션 없음
- [통과] 첫 명령 뒤 토크·전류 한계 위반 주입 → F8로 저장(결과 0), 사유 기록 — torque/current
- [통과] 정지 경로: cancel(cancel_control) 호출, disconnect 0회 — {'disconnect': 0, 'cancel': 8}
- [통과] 실행기·어댑터·watchdog 코드에 disconnect 호출 없음(정적 검사) — []
