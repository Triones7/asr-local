#!/bin/bash
set -euo pipefail
echo "Qwen ASR: model=${MODEL_ID}, gpu_budget=${GPU_MEMORY_UTILIZATION}, context=${MAX_MODEL_LEN}, timestamps=off"
exec qwen-asr-serve "${MODEL_ID}" \
  --host "${HOST}" --port "${PORT}" \
  --served-model-name "${MODEL_ID}" \
  --gpu-memory-utilization "${GPU_MEMORY_UTILIZATION}" \
  --max-model-len "${MAX_MODEL_LEN}" \
  --max-num-seqs 1 --max-num-batched-tokens 4096 \
  --limit-mm-per-prompt '{"audio":1}' \
  --swap-space 1 --dtype bfloat16 --enforce-eager
