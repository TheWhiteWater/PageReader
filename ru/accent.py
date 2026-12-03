#!/usr/bin/env python3
"""Context-aware stress for Russian TTS text via RUAccent.

  python3 accent.py in.txt > out.txt      # text with '+' before every stressed vowel (Silero notation)

Loads once (~3 min on first import: the omograph model), then ~fast per paragraph. Words that already
carry a '+' (our translit STRESS/PHRASES overrides) are respected. Works around a RUAccent/onnxruntime
mismatch: the per-word accent model expects token_type_ids that the tokenizer does not emit.
"""

import re
import sys
import numpy as np

_acc = None


def load():
    global _acc
    if _acc is None:
        from ruaccent import RUAccent
        from ruaccent import accent_model as am

        _orig = am.AccentModel.put_accent

        def put_accent(self, word):
            lower_word = word.lower()
            inputs = self.tokenizer(lower_word, return_tensors="np")
            inputs = {k: v.astype(np.int64) for k, v in inputs.items()}
            need = {i.name for i in self.session.get_inputs()}
            if "token_type_ids" in need and "token_type_ids" not in inputs:
                inputs["token_type_ids"] = np.zeros_like(inputs["input_ids"])
            inputs = {k: v for k, v in inputs.items() if k in need}
            outputs = self.session.run(None, inputs)
            names = {o.name: i for i, o in enumerate(self.session.get_outputs())}
            logits = outputs[names["logits"]]
            probs = am.softmax(logits)
            scores = np.max(probs, axis=-1)[0]
            labels = np.argmax(logits, axis=-1)[0]
            pred = [{"label": self.id2label[str(label)], "score": float(s)} for label, s in zip(labels, scores)]
            return self.render_stress(word, pred)

        am.AccentModel.put_accent = put_accent
        _acc = RUAccent()
        _acc.load(omograph_model_size="turbo3.1", use_dictionary=True, tiny_mode=False)
    return _acc


def accent(text):
    """Stress a paragraph. Pre-marked words (with '+') are protected from RUAccent and restored after."""
    acc = load()
    keep = {}

    def hide(m):
        key = f"QQ{len(keep)}QQ"
        keep[key] = m.group(0)
        return key

    protected = re.sub(r"[А-Яа-яЁё]*\+[А-Яа-яЁё+]*", hide, text)
    out = acc.process_all(protected)
    for key, val in keep.items():
        out = re.sub(key, val, out, flags=re.I)
    return out


if __name__ == "__main__":
    src = open(sys.argv[1], encoding="utf-8").read() if len(sys.argv) > 1 else sys.stdin.read()
    sys.stdout.write("\n".join(accent(p) if p.strip() else p for p in src.split("\n")))
