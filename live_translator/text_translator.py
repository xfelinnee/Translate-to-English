"""English to Brazilian Portuguese text translation.

Uses OPUS-MT tc-big en-pt (University of Helsinki, CC-BY 4.0) converted for
CTranslate2, the same engine Whisper runs on. The model is downloaded once
into models/ and checked against a pinned SHA-256 before it is used.
"""
import hashlib
import re
import shutil
import ssl
import urllib.request
import zipfile
from pathlib import Path

import truststore

MODEL_DIR_NAME = "opus-mt-tc-big-en-pt"
MODEL_URL = (
    "https://github.com/xfelinnee/Translate-to-English/releases/download/"
    "en-pt-model-1/opus-mt-tc-big-en-pt-ct2.zip"
)
MODEL_SHA256 = "aae25dcbd37ed01fb7aad67a4b5901da627230f2d4bddccecd0f0d2597327159"
MODEL_SIZE_MB = 411
# The model can write European or Brazilian Portuguese; this asks for Brazilian.
TARGET_TOKEN = ">>pob<<"
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


class TextTranslator:
    def __init__(self, models_dir: Path, device: str, compute_type: str, status):
        self.dir = models_dir / MODEL_DIR_NAME
        self.device, self.compute_type, self.status = device, compute_type, status
        self.translator = None
        self.sp_source = self.sp_target = None

    @property
    def loaded(self) -> bool:
        return self.translator is not None

    def load(self) -> None:
        import ctranslate2
        import sentencepiece

        if not (self.dir / "model.bin").exists():
            self._download()
        self.status("Loading the English → Portuguese model…")
        self.translator = ctranslate2.Translator(
            str(self.dir), device=self.device, compute_type=self.compute_type
        )
        self.sp_source = sentencepiece.SentencePieceProcessor(model_file=str(self.dir / "source.spm"))
        self.sp_target = sentencepiece.SentencePieceProcessor(model_file=str(self.dir / "target.spm"))

    def translate(self, text: str) -> str:
        # One sentence at a time: given several at once, the model sometimes
        # leaves one out. They go through together as a single batch.
        sentences = [s for s in SENTENCE_END.split(text.strip()) if s]
        if not sentences:
            return ""
        batch = [[TARGET_TOKEN] + self.sp_source.encode(s, out_type=str) + ["</s>"] for s in sentences]
        results = self.translator.translate_batch(batch, beam_size=4, max_decoding_length=256)
        return " ".join(self.sp_target.decode(r.hypotheses[0]).strip() for r in results)

    def _download(self) -> None:
        part = self.dir.parent / (MODEL_DIR_NAME + ".zip.part")
        self.dir.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        done = 0
        # Check the HTTPS certificate against Windows' own trusted list; Python's
        # built-in one can't verify GitHub's certificate on many PCs.
        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        with urllib.request.urlopen(MODEL_URL, timeout=60, context=context) as response, open(part, "wb") as out:
            while chunk := response.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                self.status(f"Downloading the English → Portuguese model… {done >> 20} / {MODEL_SIZE_MB} MB")
        if digest.hexdigest() != MODEL_SHA256:
            part.unlink(missing_ok=True)
            raise RuntimeError("the downloaded model doesn't match its checksum, so it wasn't used")

        tmp = self.dir.parent / (MODEL_DIR_NAME + ".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(part) as z:
            for name in z.namelist():  # only plain file names, nothing that points outside
                if "/" in name or "\\" in name or name.startswith("."):
                    raise RuntimeError(f"unexpected file in the model download: {name}")
            z.extractall(tmp)
        part.unlink()
        shutil.rmtree(self.dir, ignore_errors=True)
        tmp.rename(self.dir)
