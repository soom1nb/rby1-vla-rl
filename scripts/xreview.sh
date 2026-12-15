#!/usr/bin/env bash
# 사용: scripts/xreview.sh <type> <tag> <instruction.md> [첨부파일...]
#   type: blind(Pass 1, 통합 근거·자체 검토 첨부 금지) | merge(Pass 2) | recheck(수정 확인)
set -euo pipefail
REPO=$(git rev-parse --show-toplevel); cd "$REPO"
if (( $# < 3 )); then echo "사용: $0 <type> <tag> <instruction.md> [첨부파일...]" >&2; exit 1; fi
TYPE="$1"; TAG="$2"; INSTR="$3"; shift 3
REV="docs/crossval/reviews"
COMMON="$REV/_prompts/_common_rules.md"
DATE=$(date +%Y%m%d)
OUT="$REV/gemini_${TYPE}_${TAG}_${DATE}.md"
RAW="$REV/_raw/gemini_${TYPE}_${TAG}_${DATE}.json"
if [[ -e "$OUT" ]]; then   # 같은 날 다시 돌려도 이전 결과를 덮어쓰지 않음
  T=$(date +%H%M%S); OUT="${OUT%.md}_${T}.md"; RAW="${RAW%.json}_${T}.json"
fi
MODEL="${XREVIEW_MODEL:-gemini-4-neon-high}"
mkdir -p "$REV/_raw"

# 0) 입력 점검
for f in "$COMMON" "$INSTR" "$@"; do
  [[ -f "$f" ]] || { echo "없는 파일: $f" >&2; exit 1; }
done
case "$TYPE" in blind|merge|recheck) ;; *) echo "type은 blind | merge | recheck: $TYPE" >&2; exit 1;; esac
if [[ "$TYPE" == "blind" ]]; then   # Pass 1은 blind: 통합 계획·자체 검토 첨부 금지
  for f in "$@"; do
    case "$f" in *docs/merge/*|*claude_self_review*) echo "blind에는 통합 근거·자체 검토를 첨부하지 않는다: $f" >&2; exit 4;; esac
  done
fi

# 1) 프롬프트 조립 (저장소 밖 임시파일)
PF=$(mktemp /tmp/xreview_prompt.XXXXXX); WORK=""
trap 'rm -rf "$PF" ${WORK:+"$WORK"}' EXIT
{ cat "$COMMON"; echo; cat "$INSTR"; echo
  for f in "$@"; do printf '\n<file path="%s">\n' "$f"; cat "$f"; printf '\n</file>\n'; done
} > "$PF"
SIZE=$(wc -c < "$PF")
if (( SIZE > 120000 )); then echo "프롬프트 ${SIZE}B > 120KB: 첨부파일을 나눠서 실행" >&2; exit 2; fi

# 2) 빈 임시 작업폴더에서 실행 (auto 모드가 저장소를 수정할 수 없게 격리)
WORK=$(mktemp -d /tmp/xreview_ws.XXXXXX)
BEFORE=$(git status --porcelain -- . ":!$REV")
if [[ "${XREVIEW_PTY:-0}" == "1" ]]; then
  CMD="agy -p \"\$(cat $(printf %q "$PF"))\" --model $(printf %q "$MODEL") --output-format json --print-timeout 20m < /dev/null"
  (cd "$WORK" && script -qec "$CMD" /dev/null) | tr -d '\r' > "$RAW"
else
  (cd "$WORK" && agy -p "$(cat "$PF")" --model "$MODEL" \
     --output-format json --print-timeout 20m < /dev/null) > "$RAW"
fi

# 3) 저장소 무결성 확인
AFTER=$(git status --porcelain -- . ":!$REV")
if [[ "$BEFORE" != "$AFTER" ]]; then echo "경고: 작업트리 변경 감지 → git diff 확인" >&2; exit 3; fi

# 4) 저장 (JSON 파싱에 실패하면 원문 그대로)
{ printf -- '---\nreviewer: gemini (%s, agy)\ntype: %s\ntag: %s\ndate: %s\ninputs: [%s]\n---\n\n' "$MODEL" "$TYPE" "$TAG" "$DATE" "$*"
  jq -r '.response' "$RAW" 2>/dev/null || cat "$RAW"
} > "$OUT"
echo "$OUT"
