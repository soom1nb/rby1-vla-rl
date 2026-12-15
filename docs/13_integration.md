# 왼손 삽입 통합 기록

2026년 12월 14일 기준. 실행 순서는 [통합 안내](../rby1_resfit/README.md)를 따른다. 기존 설계 문서의 현장 수치와 분산 배치는 실측 전 계획이다.

| 검토 결과 | 반영 내용 | 확인 방법 |
|---|---|---|
| 파일럿이 본 데이터와 백업을 삭제할 수 있었음 | 변환기는 새 출력만 허용한다. 파일럿과 본 학습의 데이터, 정규화 통계, 실험 이름을 분리했다. 커넥터 설정에서 강제 덮어쓰기를 거부한다. | [변환·해시 테스트](../rby1_resfit/tests/test_filter.py) |
| 모의 모드 오타, 중단 성공 처리, 시연 오염 | 실제 모드 명시, 카메라와 모델 사전 검사, 명시적 결과, 목표 명령 기록, 검수된 성공만 별도 추출, 실측 시간으로 속도 계산 | [녹화 테스트](../rby1_resfit/tests/test_record_safety.py) |
| 오른팔 보정, 좌표계 불일치 | 16차원 중 왼팔 7:14만 바꾼다. SDK 26축 중 17:24를 이용한다. 포트 XYZ를 EE 좌표계로 회전하고 기본 목표의 감쇠 역자코비안으로 변환한다. | [수치 미분과 +Z 시험](../rby1_resfit/tests/test_integration.py) |
| 서로 다른 영상 크기와 84픽셀 | π0.5에는 카메라별 uint8 HWC, RL에는 왼쪽 손목 3×84×84를 사용한다. | [통신 규격 검사](../rby1_resfit/tests/test_pi05_protocol.py) |
| 시간 초과, 청크, 시연 종단 | 종료 할인 0, 40개 중 20개 소비, 정렬 시작 시 재요청, 30프레임에 29개 전이, 마지막 행동에만 보상 | [버퍼와 Q 학습 시험](../rby1_resfit/tests/test_rl.py) |
| 비동기 큐와 연결 순서 | 유효성 검사와 추론 서버 연결을 먼저 한다. 이미 대기 중인 명령만 보호한다. 준비 실패와 비정상 추론은 중단한다. 컨트롤러 오류를 자동 해제하지 않는다. | [가짜 장비와 서버를 쓴 검사](../rby1_resfit/tests/test_async.py) |
| (12/14 2차 검토) 자세 오차가 미터 단위 그대로 입력됨 | 시연 평균·표준편차로 z-score한다(하한 1 mm, 0.01 rad). 예전 형식 체크포인트는 불러오지 않는다 | [정규화 시험](../rby1_resfit/tests/test_rl.py) |
| (12/14 2차 검토) critic head가 행동을 LayerNorm trunk로만 받음 | ResFiT `SpatialEmbQEnsemble`처럼 head 입력에 proprio·a_base·행동을 직접 붙인다 | [head 기울기 시험](../rby1_resfit/tests/test_rl.py) |
| (12/14 2차 검토) 첫 명령 뒤 한계 위반 시 시도 전체가 사라짐 | F8, 보상 0으로 저장한다. 관측 지연·추론 초과·watchdog 상실(`SystemFault`)만 무효로 버린다 | [F8 기록 시험](../rby1_resfit/tests/test_integration.py) |
| (12/14 2차 검토) 과삽입 여유 2 mm가 코드에 고정됨 | `Limits.over_insertion`으로 옮겼다. 파일럿의 체결 순간 명령 깊이로 정한다 | [과삽입 시험](../rby1_resfit/tests/test_integration.py) |
| (12/14 2차 검토) 커넥터를 놓치면 그리퍼가 더 닫혀 F2를 못 잡음 | 선택 임계 `Rule.empty`를 추가했다. 기본값은 꺼짐이라 기존 동작과 같다 | [낙하 판정 시험](../rby1_resfit/tests/test_integration.py) |
| (12/14 실행기) 실장비 실행기 없음 | `robot_run`(dry/base_only/zero/train/eval/ab, 단계 강제), `Rby1Env` 어댑터, `HoldRby1`(hold 1 s; 정지는 통합에서 `cancel_control`로 바꿈, ADR-036), 운영자 키, `safety.yaml`+로더(null이면 거부), learner 서비스(CUDA 필수), 스냅숏 교환(rsync), 보존 정책. 로봇에서는 아직 돌리지 않았다 | [실행기 테스트](../rby1_resfit/tests/test_robot_run.py) |
| (12/14 실행기) 포트 자세 기록과 임계 후보 | `capture_port_pairs`(로봇 상태만 읽음), `pilot_report`의 g_close/g_open/g_empty, step·tracking, 작업공간, over_insertion, d_on/d_off, action_scale 후보와 정렬 시작 손목 각도 분포 | [도구 테스트](../rby1_resfit/tests/test_tools.py) |
| (12/14 실행기) 회전 residual | 포트 축 1~2개 회전 보정을 config 플래그로 추가(기본 꺼짐). 병진과 회전을 한 번의 DLS로 풀어 서로 끌지 않는다 | [회전 시험](../rby1_resfit/tests/test_collect.py) |
| 평가 누락 | 시작 조건별 순서와 정책 배정을 무작위화한다. 무효 시도, 실패 유형, 체결 시간, Wilson 구간, 완전한 짝과 전체 작업 단계별 비율을 나눠 집계한다. | [평가 테스트](../rby1_resfit/tests/test_ab.py) |

## 직접 확인한 범위

- 개발 PC에서 LeRobot 0.6.2로 모의 녹화, 중단, 이어쓰기와 정렬 표시를 확인했다. 640×480 전면과 480×640 손목 영상이 있는 임시 모의 데이터로 승인 및 제외 조건을 재현했다. 원본 모의 기록은 검수에서 제외됐다.
- OpenPI가 고정한 LeRobot 커밋과 datasets 3.6.0 조합으로 변환된 v2.1 모의 시연의 처음·중간·마지막 프레임을 읽었다. 행동 텐서는 40×16이었다. 녹화용 datasets 4.x의 스키마는 변환 후 그대로 넘기지 않는다.
- 로컬 URDF와 SDK의 FK 수치 미분, 합성 3차원 보정과 왼팔 외 채널 보존을 검사했다. 기본 크기 Q 10개, 배치 256으로 CPU 업데이트 4회를 확인했다. 축소 모델은 이어 학습한 결과와 한 번에 학습한 결과가 일치했다.
- (12/14 실행기) `robot_run mock-setup`으로 만든 모의 파일로 dry → base_only → zero → train(학습기 같은 프로세스) → eval → ab를 끝까지 돌렸다. 단계 순서 위반, 미승인·빈 safety.yaml, `--real`·`allow_real` 누락은 로봇 연결 전에 거부된다. 실제 로봇, 리더암, 카메라, rsync, GPU learner로는 아직 돌리지 않았다.
- 서버 검사는 가짜 정책과 메모리 내 통신으로 요청 직렬화와 체크포인트 이름 대조를 확인했다. 실제 π0.5 가중치 로드, GPU 학습, UPC 통신 지연, 실물 포트 축과 로봇 제어 성능은 아직 확인하지 않았다.

- (12/14 2차 검토) 장난감 bandit: 빈 손목 영상, 자세 오차만으로 ±2 mm 횡오차를 0.7 mm 안으로 보정해야 성공하는 1스텝 과제다. 실제 Model M J⁺를 쓰고 보정 0의 성공률은 11~13%다. 수정 전 학습기(미터 입력)는 7,340 update 동안 6.5~13%에 머물렀다. 자세 오차를 정규화하면 두 시드 모두 1,324 update에서 100%였다. 수정 전 학습기에 mm 단위를 넣어도 100%였으므로 효과는 정규화에서 나온다. critic skip의 효과는 이 과제로 구분되지 않았다.

## 남은 현장 작업

1. 카메라 시리얼, Model M 1.2, 실제 녹화 주기와 정렬 경계를 파일럿으로 확인한다.
2. 측정한 입구와 체결 자세로 포트 축·깊이를 검증한다. 양팔의 작업공간과 힘·전류·속도 한계를 실측하고, 독립 정지 감시·명령 만료·리셋을 검증한다.
3. 실장비 어댑터(`executor/rby1_env.py`)와 실행기(`executor/robot_run.py`)를 로봇에서 검증한다: hold 만료 동작(`docs/08` §3), 30 Hz 주기, 리셋 `t`(Claude 추가, ADR-033), 카메라 시간, UPC CPU actor 추론 시간. safety.yaml 값은 모두 [결정 필요]라 그 전에는 실행기가 시작하지 않는다.
4. 검수된 실제 시연으로 π0.5를 학습한 뒤 보정 0 재생을 확인한다. 같은 초기 조건을 쓴 동기 A/B 실험을 거쳐 성공률을 판단한다.
