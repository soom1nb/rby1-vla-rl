# 포트 보정부터 분리 학습까지

기존 `feature/resfit-live-evaluation`의 왼손 최초 파지 → 오른손 헤드 파지 → 왼손 재파지 → 오른손 보드 지지 → 왼손 정렬·삽입 순서와 영상 평가 형식을 유지한다. 보정은 정렬 구간에서 왼팔에만 적용하는 포트 기준 XYZ 병진이다. 실측 설정과 장비 점검은 현장 담당자가 수행한다. 자동 원점 복귀, 자동 리셋, 페달 입력은 사용하지 않는다.

## 수집과 파일럿

- [일반 시연 키 안내](recording_keys.md)와 포트 기록용 키를 구분한다.
- 포트 자세는 기존 `tools.record_pairs`의 Enter 방식 또는 `rby1_resfit.tools.capture_port_pairs`의 단축키 방식 중 하나로 수집한다. 두 경로 모두 기본 10회 측정으로 흔들림과 오래된 관측을 확인한다. 단축키 방식은 `--config rby1_resfit/configs/robot.local.yaml --output "$run/pairs.npz"`를 사용한다. `a` 입구, `i` 체결, `u` 마지막 취소, 최소 5쌍 뒤 `w` 저장, `q` 두 번은 저장 없이 종료다. 단축키 방식은 검사 실패 때도 원본을 남긴다. 실패한 쌍은 다시 수집한다.
- 파일럿 녹화 후 저장소 루트에서 아래 오프라인 도구를 사용한다. `run`은 실험 폴더, `pilot`은 v3 데이터셋 폴더다.

```bash
source ./env.sh
python -m rby1_resfit.tools.calibrate_port "$run/pairs.npz" "$run/port.npz"
python -m rby1_resfit.tools.pilot_report --dataset-root "$pilot" --port "$run/port.npz" --frames-out "$run/frames"
```

`<pilot>_resfit_meta/pilot_report.json`의 제외 목록과 정렬 경계 영상을 먼저 본다. 정상 시연으로 측정한 후보만 참고한다. `--empty-episodes`는 별도로 확인한 빈손 파지 에피소드 번호 목록이다. 시연 버퍼 생성 후 같은 포트의 `--base-manifest "$run/demos/manifest.json"`를 추가하면 보정 범위 추정에 사용한다. 후보는 승인된 설정에 자동 반영되지 않는다. 양팔 배열 순서는 오른팔 다음 왼팔이다. 빈 항목과 시연으로 알 수 없는 한계는 현장 검토가 필요하다.

## 실행 단계

[실행기 준비](14_live_rl.md)를 마친 뒤 같은 로봇 설정, 현장 한계, 포트 파일, π0.5 ID 및 서버 주소로 다음 단계를 진행한다. 기본 기록은 `--run` 아래 `stage_log.jsonl`이다. 별도 실험 폴더를 쓸 때는 같은 `--stage-log` 파일을 지정한다.

1. `--dry --mode base_only`로 관측과 π0.5 응답을 확인한다. 실물 전송 허용 여부는 별도로 검사한다. 이 스위치만 바꾸면 관측 기록이 유지된다.
2. 현장 승인 후 정렬 전용 `base_only`를 평가한다. 두 단계 모두 RL 체크포인트가 필요 없다. 전체 작업 `base_only`도 관측 확인 뒤 가능하지만 정렬 전용 단계로 집계되지 않는다.
3. `zero`는 같은 시연·설정으로 만든 미학습 `--checkpoint "$run/init.pt"`가 필요하다. 전송 전 제안에 보정이 없어야 하며, 기록된 왼팔 명령과 기본 목표의 차이도 1e-6 rad 미만이어야 한다.
4. 이후 `train`, `eval`, `blind`를 사용한다. 평가 결과와 전체 작업은 온라인 학습에서 제외한다.

통과는 지정한 횟수의 유효한 기록과 정지 여부를 확인한 결과다. 삽입 성공률과 현장 운용 승인은 따로 판단한다. 0회, 무효, F8 또는 중단은 통과할 수 없다. 앞 단계를 다시 시작하면 기존 단계와 이후 통과 기록이 무효가 된다. 유효한 전송과 관측으로 확인한 F8은 이후 무효·종료 입력으로 지워지지 않는다. 불완전한 전송은 학습에서 제외하며 시도 폴더의 `result.json`에서 정지 여부와 오류를 확인한다.

## 별도 GPU 학습 PC

기존 단일 프로세스 학습도 계속 사용할 수 있다. 분리 학습은 같은 시연 파일과 학습 설정으로 만든 초기 체크포인트를 실행 PC에 준비한다. 두 PC의 실험 디렉터리는 분리한다. GPU PC의 새 전용 폴더에서 다음 명령을 사용한다.

```bash
source ./env.sh
python -m rby1_resfit.rl.learner_service --run "$HOME/rb_runs/learner_01" --demos "$demos" --device cuda
```

- 실행 PC의 정렬 `train`에서 `--checkpoint "$run/init.pt"`와 `--learner user@host:/absolute/path/to/learner_01`을 지정한다. 마운트한 학습 폴더 경로도 가능하다. 이때 `--demos`는 학습 PC에서만 지정한다. SSH 방식은 양쪽 rsync와 비대화형 SSH 연결이 필요하다.
- 시작 전 실행 ID, 해시, 이력, 시연, 정렬 규칙, 모델 설정을 확인한다. 한 회차 지연까지 허용하며 학습기가 더 뒤처지면 기다린다. 한 시도 중에는 모델을 교체하지 않는다. 연결이 끊기면 같은 경로로 재개한다. 학습기는 전체 체크포인트와 누적 NPZ에서 복구한다.
- 같은 실행 PC 폴더와 `--learner`로 정렬 `eval`을 하면 최신 시도까지 반영된 모델을 한 평가 세션 동안 고정한다. 유효 결과를 `eval_scores.json`에 집계해 학습 PC로 보낸다. 별도의 눈가림 평가와 전체 작업에는 고정된 체크포인트를 직접 지정한다.
- 학습기 전용 `ckpt/`, `actor/`는 새 모델을 게시할 때 최근 3개, 25회 간격, 평가 성공률 최고 모델을 남기고 나머지 번호 파일을 정리한다. 성공률 동률이면 최신 모델을 남긴다. 따로 보관할 모델은 이 두 폴더 밖에 복사한다. 실험당 실행 PC 하나와 학습 서비스 하나를 사용한다.
