---
reviewer: gemini (gemini-4-neon-high, agy)
type: recheck
tag: adr051b
date: 20261217
inputs: [docs/crossval/reviews/gemini_recheck_adr051_20261217.md docs/crossval/reviews/_inputs_adr051/fix.diff docs/crossval/reviews/_inputs_adr051/rby1_resfit/data/validate_samples.py docs/crossval/reviews/_inputs_adr051/rby1_resfit/tests/test_record_safety_head.py]
---

## §1 결론

**`review-fixes`에 푸시 가능** — 기존 P1 결함(U-01~U-04)과 P2 결함(U-05~U-08)이 정적으로 해소되거나 사용자 결정(ADR-049)으로 정리되었으며, `fix.diff`에서 새로 유입된 P0/P1 결함은 없다.

---

## §2 판정 표

| ID | 판정 | 근거 | 비고 |
|---|---|---|---|
| U-01 | 부분 동의 | `rby1_resfit/data/validate_samples.py:42-54`의 `timing()`이 `:50`에서 `"dt_max_ms"`를 반환해 `timing_warning()`(`:57-66`)의 `KeyError`에 의한 조용한 에피소드 제외 위험은 해소됨. | `validate_timing` 잔존 참조 부재(grep 결과)와 기존 테스트의 주기 초과 제외 단언 여부는 테스트 파일 미첨부로 직접 확인하지 못함. |
| U-02 | 동의 | `rby1_resfit/data/record_with_stages.py:45-48`에서 `SAFETY_FIELD`에 `action_mode`, `ee_dt`, `threshold`, `hold_time`, `factor`, `gains`를 추가하고, `:84-85`에서 `key.split(".")[-1] == "config_path"`를 모드와 무관하게 차단함. `rby1_resfit/tests/test_record_safety.py:57-67` 단언과도 일치함. | `config_rby1.py` 전체는 이번 재확인에 미첨부이나, 정규식이 `robot.` 직후 최상위 세그먼트만 매칭하므로 `robot.cameras.*`, `robot.address`, `robot.type`, `robot.model`, `robot.use_*`, `stage.config` 등 실장비 녹화 필수 옵션을 막지 않음. |
| U-03 | 동의 | 사용자 확정 결정(ADR-049) 유지이며, 기존 보고서 §3-1 확인대로 HF 업로드 목적지는 공식과 동일함. | 공식 `lerobot-record`와의 로컬 경로 차이 및 `--dataset.root=.` 사용 시 상위 디렉터리 생성 주의점은 운영 문서에 명시해 두는 것이 바람직함(푸시 차단 사유 아님). |
| U-04 | 동의 | `rby1_resfit/data/record_with_stages.py:576-578`에서 `meta_dir == root / RESFIT_META`가 아니면 `데이터셋 밖 {meta_dir}는 올라가지 않음`을 출력해 오안내를 제거함. 기본 경로일 때는 기존 출력 문자열과 동일함. | `meta_dir.resolve()` 미사용으로 비정규 경로 입력 시 보수적 경고(오탐)나 `root` 하위 다른 폴더 지정 시 문구 부정확 가능성이 있으나 P3 수준. |
| U-05 | 부분 동의 | `rby1_resfit/data/merge_sessions.py:92-98`에서 `source_dataset_root`와 `dataset_root`에 `.resolve().name`을 적용해 `(c)`(`--output .`/`--sources .` 빈 문자열)를 수정했고, 병합 시 구 세션 절대경로도 basename으로 정화됨. | `(a)(b)`를 문서 안내로 처리하는 방향은 P2로 수용 가능하나, `recording_options.md` 수정분은 `fix.diff`에 미첨부되어 문구는 직접 확인하지 못함. |
| U-06 | 동의 | `rby1_resfit/data/record_with_stages.py:222`가 `STAMP.sub("", repo_id)`로 실전/파일럿 ID와 비교해 스탬프 ID 우회를 차단함. `rby1_resfit/tests/test_record_safety.py:35,95`에서 `self.valid[4]`(`--dataset.repo_id`) 치환 테스트도 코드와 일치함. | — |
| U-07 | 동의 | `rby1_resfit/data/merge_sessions.py:26,114-115`에서 `merge()` 실행 전에 `re.fullmatch(r"[\w.-]+/[\w.-]+", args.push_to_hub)`로 검증해 `--push_to_hub true` 등 오입력을 즉시 차단함. | `merge_sessions.py:16` 주석 정리 및 `--push_to_hub` mock 단위 테스트는 미포함(푸시 차단 사유 아님). |
| U-08 | 동의 | `rby1_resfit/tests/test_record_safety.py:44`의 `argv`가 `--dataset.repo_id=team/vlarl`을 사용해 `:62-63`의 `mock_argv`가 실전/파일럿 ID 보호 검사에 걸리지 않음. | — |
| U-09 | 동의 | P3이며 `rby1_env._camera_time`의 객체 동일성 검사로 오래된 타임스탬프 오용이 차단됨. `camera_realsense.py` 원본 유지를 우선하는 판단이 타당함. | — |

---

## §3 새 P0/P1

**없음.** (`fix.diff` 정적 점검 결과)

- **`SAFETY_FIELD` 오차단 여부 (`rby1_resfit/data/record_with_stages.py:45-48`)**: `\w*`가 `.`을 포함하지 않고 `robot\.`로 시작하므로 `robot.cameras.*`, `teleop.*`, `dataset.*`, `stage.*` 및 `robot.{type,address,model,id,calibration_dir,use_*}` 등 실장비 녹화에 필요한 옵션을 막지 않는다.
- **`config_path` 차단 부작용 여부 (`rby1_resfit/data/record_with_stages.py:84-85`)**: `key.split(".")[-1] == "config_path"`는 `--stage.config` 등 정상 인자를 통과시키고 `draccus` 설정 파일 우회 인자(`--config_path`, `--robot.config_path` 등, 공백 구분 형식 포함)만 차단한다.
- **테스트 단언 정합 (`rby1_resfit/tests/test_record_safety.py:35,44,57-67,95`)**: `action_mode`/`ee_hold_time`/`ee_reset_position_threshold`의 `"안전 한계"` 차단·mock 허용, `--robot.config_path=x.yaml`의 `SystemExit`(in `split_args`), `self.valid[4]` 스탬프 실전 `repo_id` 거부 단언 모두 수정된 구현과 일치한다.

