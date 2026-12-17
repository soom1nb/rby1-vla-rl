# ADR-051 재확인: U-01~U-09 처리 (9fa2911..f5bef80)

너는 `gemini_recheck_adr051_20261217.md`(첨부)에서 U-01~U-09를 지적한 리뷰어다. Claude Code의 처리는 아래와 같다. 이번에는 이 처리만 본다. 사용자는 이번 작업에서 단위 테스트를 돌리지 않기로 했다(결정, 바꾸자고 제안하지 말 것). 따라서 "테스트를 돌린 뒤 푸시"는 판정 근거가 될 수 없고, 정적 근거로만 판정한다.

| ID | 처리 | 근거 |
|---|---|---|
| U-01 | 결함 아님 | `validate_samples.py:50`의 `timing()`이 `dt_max_ms`를 반환한다. 저장소 전체 grep에서 `validate_timing` 참조는 남아 있지 않다(삭제됨) |
| U-02 | 고침 | `SAFETY_FIELD`에 `action_mode`, `ee_dt`, `threshold`, `hold_time`, `factor`, `gains` 추가. `split_args`가 모든 `*.config_path`를 모드와 상관없이 거부. `config_rby1.py` 전 필드에 대해 정규식을 돌려 보니 무관한 필드(`address`, `cameras`, `use_*`, `model` 등)는 걸리지 않는다 |
| U-03 | 유지(사용자 결정 ADR-049) | 공식은 같은 `--dataset.root`로 다시 녹화하면 기존 폴더 때문에 거부된다. 사용자가 이 경우에도 시각이 붙은 새 폴더를 원했다. 87개도 이 방식으로 녹화했다. HF 목적지는 공식과 같다(네 §3-1 판정) |
| U-04 | 고침 | 데이터셋 밖 `meta_dir`면 업로드 안내에 "올라가지 않음"을 표시. 업로드 자체를 막지 않는 것은 공식 `push_to_hub`와 같게 두기 위해서다 |
| U-05 | (c) 고침, (a)(b) 문서 안내 | `merge_sessions`가 `Path(...).resolve().name`. 이전 세션 JSON의 절대경로·`note`는 문서(`recording_options.md`)에 업로드 전 확인 안내 |
| U-06 | 고침 | `validate_options`가 `STAMP.sub("", repo_id)`로 표준 ID와 비교 |
| U-07 | 고침 | `merge()` 전에 `--push_to_hub` 값이 `OWNER/NAME` 형식인지 검사 |
| U-08 | 결함 아님 | `test_record_safety.py:44`의 `argv` repo_id는 `team/vlarl`(첨부 `test_record_safety_head.py`) |
| U-09 | 유지(P3) | `rby1_env._camera_time`의 동일성 검사가 남은 쌍의 오용을 막는다 |

첨부: `fix.diff`(이번 수정), `validate_samples.py` 1-70, `test_record_safety.py` 27-70, 원래 보고서.

할 일:
1. 아홉 건마다 `동의` / `부분 동의` / `반대`와 근거(file:line).
2. `fix.diff`가 새 결함을 만들었는지(정규식이 실장비 녹화에 꼭 필요한 옵션을 막는지, `config_path` 거부가 정상 인자를 막는지, 테스트 단언이 코드와 맞는지).
3. 이 브랜치를 review-fixes에 푸시해도 되는지 한 줄.

출력: §1 결론(푸시 가능 여부 한 줄) · §2 판정 표 | ID | 판정 | 근거 | 비고 | · §3 새 P0/P1(있을 때만)
