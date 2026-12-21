#!/bin/zsh
# Rebuild the local environment on an Apple Silicon Mac with uv installed.
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
if [[ ! -f .venv/bin/python ]]; then
    uv venv --python 3.12 .venv
fi
uv pip install --python .venv/bin/python --link-mode copy -r requirements.txt
mkdir -p models
fetch_verified_model() {
  local url="$1" dest="$2" sha="$3"
  curl -fL --retry 3 "$url" -o "$dest.part"
  echo "$sha  $dest.part" | shasum -a 256 -c -
}
if [[ ! -s models/rmvpe.onnx ]]; then
  fetch_verified_model 'https://huggingface.co/lj1995/VoiceConversionWebUI/resolve/main/rmvpe.onnx' models/rmvpe \
    5370e71ac80af8b4b7c793d27efd51fd8bf962de3a7ede0766dac0befa3660fd
  mv models/rmvpe.part models/rmvpe.onnx
fi
if [[ ! -s models/UVR-MDX-NET-Voc_FT.onnx ]]; then
  fetch_verified_model 'https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/UVR-MDX-NET-Voc_FT.onnx' models/mdx \
    534b2070fcc7df514b13ef660dc8cbb328679c2374d04354a5c42bb14ecce111
  mv models/mdx.part models/UVR-MDX-NET-Voc_FT.onnx
fi
for component in encoder segmenter bd2dur estimator; do
  if [[ ! -s models/game/$component.onnx ]]; then
    fetch_verified_model 'https://github.com/openvpi/GAME/releases/download/v1.0.3/GAME-1.0.3-medium-onnx.zip' models/game \
      5b7a21e64c6310efac399f5d12838fffa70565be162436b5a4a65f290721e7d8
    mkdir -p models/game
    unzip -joq models/game.part -d models/game
    rm models/game.part
    break
  fi
done
if [[ ! -x 拾谱.app/Contents/MacOS/ShiPu ]]; then
    ./mac/build.sh
fi
if [[ ! -s models/htdemucs_6s.onnx ]]; then
  fetch_verified_model 'https://huggingface.co/StemSplitio/htdemucs-6s-onnx/resolve/49df9b6989cf2150840ea65b0bef77a2e471b678/htdemucs_6s_fp16weights.onnx' models/htdemucs \
    7ce55792e2231c93fbf92de95f5fd5b3a5e6c89f7db690dfd693e8f1dce56869
  mv models/htdemucs.part models/htdemucs_6s.onnx
fi
if [[ ! -s models/basic_pitch.onnx ]]; then
  fetch_verified_model 'https://raw.githubusercontent.com/spotify/basic-pitch/main/basic_pitch/saved_models/icassp_2022/nmp.onnx' models/basic_pitch \
    2c3c1d144bfa61ad236e92e169c13535c880469a12a047d4e73451f2c059a0ec
  mv models/basic_pitch.part models/basic_pitch.onnx
fi
