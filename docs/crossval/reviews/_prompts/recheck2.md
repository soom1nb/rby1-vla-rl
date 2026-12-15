# Recheck 2: Step 3–4 수정 확인(변경 항목만)

너는 Pass 1·2와 첫 recheck(`R-01`~`R-07`)를 한 리뷰어다. Claude Code가 남은 항목을 처리했다. 첨부는 다음 세 가지다.
- `recheck2_resolution.md`: resolution.md의 §5(첫 recheck 판정)와 §6(이번 처리표)
- `recheck2_diff.patch`: `ce96f8d..HEAD`의 코드·설정·문서 diff(앞뒤 3줄 문맥, 리뷰 산출물 제외). R-01 수정(`26b7690`), 녹화 경로 되돌림(`4181a72`, A-01을 X 브랜치와 같게. X의 녹화는 실로봇에서 동작이 확인됐다), Step 3–4 수정(`ad09a86`), 문서(`2ff9360`)를 담는다
- 사용자 지시로 이번 수정의 테스트는 **작성만 하고 실행하지 않았다**. 전체 verify도 돌리지 않았다

할 일:
1. §6의 각 행이 diff에서 실제로 그 지적을 해소하는지 판정한다. 판정은 `해소` / `부분 해소` / `미해소` / `새 결함` 중 하나이고, 근거는 diff의 파일:줄로 적는다. §5의 R-01, R-02, R-04, R-06도 포함한다.
2. diff가 새로 만든 결함(회귀, 안전 우회, 예외 삼킴, 정지 누락, 버퍼 오염, 블라인드 누출, 원본 데이터 변경)을 찾는다. 새 지적의 ID는 `S-01`부터 붙이고 심각도 P0~P3를 매긴다. 특히 다음을 본다.
   - `robot_run.attempt`/`reset`의 `_halt`·`_disarm`: 정지 실패가 숨겨져 다음 시도가 진행될 수 있는가
   - `run_dry`의 watchdog: `s` 뒤 재무장, `s` 없는 정지의 판정, 종료 시 정리
   - `Rby1Env._camera_time`, `_send`의 `SystemFault` 처리: 정상 동작을 고장으로 바꾸거나 고장을 F8로 바꾸는가
   - `key_listener.escape`: 정지 키 `s`나 판정 키가 사라질 수 있는가
   - `unify_task`: 하드 링크를 통해 원본을 바꿀 수 있는가, QA 제외가 사본에서 풀릴 수 있는가
   - `noise_clip` 단위 환산(`docs/07` §5 표)의 근거가 맞는가
3. 실행하지 않은 회귀 테스트(`rby1_resfit/tests/crossval_gemini/test_watchdog_order.py`, `test_operator_paths.py`, `test_env_inputs.py`, `test_offline_tools.py`)가 diff의 코드와 맞아 통과할지 정적으로 판정한다. 실패할 것으로 보이는 테스트는 이름과 이유를 적는다.
4. diff에 없는 파일을 근거로 단정하지 않는다(`[미확인]`).

출력 형식:
- §1 결론: dry → base_only → zero 단계에 들어가도 되는지(가능 / 조건부 / 불가)와 이유 한 문단. safety.yaml의 값이 null인 항목(승인 전)은 사용자가 채울 일이므로 결함으로 세지 않는다
- §2 수정 판정 표: | ID | 판정 | 근거(file:line) | 비고 |
- §3 새 지적 표: | ID | 심각도 | 위치 | 문제 | 근거 | 확인 수준 | 제안 |
- §4 테스트 정적 판정: | 테스트 | 통과 예상 / 실패 예상 / [미확인] | 이유 |
- §5 진입 전 필수 항목: ID 목록
