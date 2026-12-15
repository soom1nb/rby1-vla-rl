# 시작 자세와 평가 기록

실물 평가를 별도 폴더에서 진행하면 [단계 확인](16_integration.md)에 사용한 파일을 `--stage-log "$run/stage_log.jsonl"`로 지정한다.

[장비 준비 및 실행기](14_live_rl.md)와 [평가 설계](10_evaluation_protocol.md)를 함께 본다. 실제 리셋은 운영자가 지그로 수행한다. 시작 자세 파일의 관절값을 로봇으로 전송하는 기능은 없다.

## 장비 없이 한 쌍 실행

저장소 루트에서 실행한다. 성공 판정과 영상은 합성 자료다. 시도 횟수를 1로 지정하면 두 번째 호출에서 같은 쌍을 이어 간다.

```bash
source ./env.sh
root=$(mktemp -d)
python -m rby1_resfit.tools.ab_assign plan "$root/ab" --pairs 1 --seed 17
python -m rby1_resfit.executor.loop --mode blind --run "$root/ab" --attempts 2
python -m rby1_resfit.tools.ab_assign score "$root/ab"
python -m rby1_resfit.executor.loop --mode eval --full-task --run "$root/full"
```

## 현장용 기준 자세 추출

학습용 원본 v3와 별도로 확보한 평가용 v3를 준비한다. 평가용 시연을 π0.5 학습, 정규화, RL 시연 버퍼, 온라인 학습에 사용하지 않는다. 평가 전용 시작 자세 30개가 있어야 서로 다른 30쌍을 배정할 수 있다. 수집 목표 80+20개와 별도로 계획한다. 아래 변수는 실제 파일 위치에 맞춰 지정한다. 명령은 저장된 자료만 읽는다.

```bash
run="$HOME/rb_runs/connector_01"
raw="$HOME/rb_data/rby1_connector_insertion"
heldout="$HOME/rb_data/rby1_connector_heldout"
site=rby1_resfit/configs/safety.local.yaml
python -m rby1_resfit.tools.sample_starts --root "$raw" --split train \
  --calibration "$run/port.npz" --safety "$site" --output "$run/train_starts.json"
python -m rby1_resfit.tools.sample_starts --root "$heldout" --split evaluation \
  --calibration "$run/port.npz" --safety "$site" --exclude "$run/train_starts.json" \
  --output "$run/eval_starts.json"
python -m rby1_resfit.executor.evaluation plan --catalogue "$run/eval_starts.json" \
  --calibration "$run/port.npz" --pairs 30 --seed 42 --run "$run/ab"
```

- 검수된 시연에서 정렬 규칙이 처음 성립한 프레임을 찾는다. 전체 시연은 왼손 → 오른손 → 왼손 전환을 먼저 확인한다. 정렬 전용은 이 이력이 필요 없다. 수동 표시와 차이가 15프레임을 넘거나 후속 프레임이 없으면 제외한다. 제외 사유는 `skipped`에 남긴다.
- 동일 관절 자세와 그리퍼 값에서 얻은 시드가 학습 목록과 겹치면 제외한다. 수치가 조금 다른 같은 장면은 자동 판별하기 어려우므로 촬영 단계에서 평가 장면을 분리한다.
- 정렬 학습에서 `--catalogue "$run/train_starts.json"`을 사용하면 순서대로 시작점을 표시한다. 특정 자세는 `--start-id`로 선택한다. 실장비 A/B는 `--mode blind --run "$run/ab" --catalogue "$run/eval_starts.json"`을 사용한다. [실행기](14_live_rl.md)의 장비 인자와 현장 승인 조건이 추가로 필요하다.
- 목록을 쓰는 경우 `--start-tolerance`에 실측한 양수 네 개를 순서대로 지정한다. 왼손 말단 위치 오차(m), 회전각(rad), 양팔 14관절 중 최대 오차(rad), 양쪽 그리퍼의 최대 정규화 오차다. 시도 전에 표시된 에피소드와 프레임을 참고해 지그, 보드, 커넥터의 위치와 파지 방향을 사람이 맞춘다. 첫 명령 전 측정값이 범위를 벗어나면 중단한다. 관절 측정만으로 물체 위치를 확인할 수 없다.

## 눈가림과 재개

실행 담당자가 배정표와 전체 폴더를 관리한다. 판정자에게는 `scores.csv`와 거기에 적힌 두 영상만 공유한다. `ab_key.json`, 모델, NPZ, 콘솔과 원본 로그는 공개하지 않는다. A/B의 의미는 쌍마다 달라질 수 있다.

같은 실행 인자로 재시작하면 다음 빈 행에서 이어 간다. 배정, 모델, 보정, 카메라 설정, 한계, 시드, 시작 허용 오차 및 이전 결과를 확인한다. 무효 판정 x는 학습과 유효 쌍 집계에서 제외한다. 예외가 발생하면 실행을 중지한다. 저장 중 중단되어 점수와 원본이 일치하지 않으면 해당 폴더를 보존하고 대조한다. 완료한 시도를 덮어쓰지 않는다. 모든 쌍의 판정이 끝나면 `python -m rby1_resfit.tools.ab_assign score "$run/ab"`로 공개 집계한다.

## 전체 작업의 여섯 단계

`--full-task`는 `--mode base_only` 또는 `--mode eval`과 함께 쓴다. 실패 시 0 다음에 집기 실패 0, 헤드 파지·재전달 실패 1, 이후 실패 2~8을 입력한다. 판정자는 `attempts/full_*/front.mp4`와 `left.mp4`를 보고 **마지막으로 완료한 단계**를 적는다. 시도별 폴더명을 키로 쓰며 무효 건은 생략한다.

```json
{
  "full_000001_실제폴더번호": {"through": "insert", "note": "표시선 도달"},
  "full_000002_실제폴더번호": {"through": "head_grasp", "note": "왼손 재파지 실패"}
}
```

선택값은 `none`(집기 전 실패), `pickup`, `head_grasp`, `handover`, `approach`, `align`, `insert` 순이다. 보드 지지와 방향은 영상에서 확인한다. 위 모의 실험에는 다음 명령으로 판정 예시를 만들고 집계할 수 있다. 실측 집계 시 사람이 작성한 판정 파일을 사용하고 `--mock`을 뺀다.

```bash
trial=$(basename "$root"/full/attempts/full_*)
printf '{"%s":{"through":"insert"}}\n' "$trial" > "$root/review.json"
python -m rby1_resfit.executor.evaluation full --mock --run "$root/full" \
  --annotations "$root/review.json" --output "$root/reviewed.csv"
```

두 MP4는 30 fps로 재생한다. 실제 관측 시각과 누적 전송 횟수는 `frames.json`에서 확인한다. 초기 관측과 추론 중 재관측도 기록하므로 프레임 수와 명령 수가 다를 수 있다. 실물의 카메라 동기, 영상 인코딩 부하, 제어 주기와 정지 응답은 현장에서 별도로 확인해야 한다.
