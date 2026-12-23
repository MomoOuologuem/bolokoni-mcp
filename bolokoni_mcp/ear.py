"""Speech to text on this computer: a NeMo FastConformer (TDT and CTC) computed with numpy alone.

Runs as its own process, started by voice.py with a Python that has numpy: the model takes
several hundred megabytes, which are given back when it ends. It reads one JSON object a line,
{"pcm": sound in base64, 16-bit mono at 16 kHz}, and answers {"ctc": text, "tdt": text}: two
readings of the same sound.

The weights are read without running anything the file contains: only tables of numbers and
plain containers are accepted. Nothing goes over the network.
"""
import base64
import collections
import io
import json
import math
import pickle
import re
import sys
import tarfile
import zipfile

import numpy as np

RATE = 16000
KINDS = {"FloatStorage": "<f4", "DoubleStorage": "<f8", "HalfStorage": "<f2", "LongStorage": "<i8", "IntStorage": "<i4",
         "ShortStorage": "<i2", "CharStorage": "i1", "ByteStorage": "u1", "BoolStorage": "?"}


class Tensors(pickle.Unpickler):
    """torch.save's archive as numpy arrays; refuses every class but the ones a table of weights needs."""

    def __init__(self, archive, root):
        super().__init__(io.BytesIO(archive.read(root + "data.pkl")))
        self.archive, self.root, self.seen = archive, root, {}

    def find_class(self, module, name):
        if (module, name) == ("collections", "OrderedDict"):
            return collections.OrderedDict
        if module == "torch._utils" and name in ("_rebuild_tensor_v2", "_rebuild_parameter"):
            return self.tensor if name == "_rebuild_tensor_v2" else (lambda data, *_: data)
        if module == "torch" and name in KINDS:
            return KINDS[name]
        raise pickle.UnpicklingError(f"refused: {module}.{name}")

    def persistent_load(self, pid):
        _, kind, key, _, _ = pid
        if key not in self.seen:
            self.seen[key] = np.frombuffer(self.archive.read(f"{self.root}data/{key}"), dtype=kind)
        return self.seen[key]

    @staticmethod
    def tensor(storage, offset, size, stride, *_):
        if not size:
            return np.array(storage[offset])
        step = storage.itemsize
        return np.lib.stride_tricks.as_strided(storage[offset:], size, [s * step for s in stride]).copy()


def read_nemo(path):
    """(weights, configuration, word pieces) of a .nemo file, without extracting it."""
    with tarfile.open(path) as tar:
        names = {m.name.lstrip("./"): m for m in tar.getmembers() if m.isfile()}
        end = lambda s: next(m for n, m in names.items() if n.endswith(s))
        config = tar.extractfile(end("model_config.yaml")).read().decode("utf-8")
        lines = tar.extractfile(end("tokenizer.vocab")).read().decode("utf-8").split("\n")  # a piece and its score
        with zipfile.ZipFile(tar.extractfile(end(".ckpt"))) as archive:
            root = next(n for n in archive.namelist() if n.endswith("data.pkl"))[:-len("data.pkl")]
            weights = dict(Tensors(archive, root).load())
    return weights, config, [line.split("\t")[0] for line in lines if line]


def swish(x):
    return x / (1 + np.exp(-np.clip(x, -60, 60)))


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -60, 60)))


class Ear:
    def __init__(self, path):
        self.w, config, self.pieces = read_nemo(path)
        w = self.w
        self.blank = w["ctc_decoder.decoder_layers.0.weight"].shape[0] - 1
        if len(self.pieces) != self.blank:
            raise ValueError(f"{len(self.pieces)} word pieces for {self.blank} outputs")
        self.layers = 1 + max(int(k.split(".")[2]) for k in w if k.startswith("encoder.layers."))
        self.width = w["encoder.layers.0.norm_out.weight"].shape[0]
        self.heads = w["encoder.layers.0.self_attn.pos_bias_u"].shape[0]
        self.scale = math.sqrt(self.width) if re.search(r"^\s*xscaling:\s*true", config, re.M | re.I) else 1.0
        self.durations = w["joint.joint_net.2.weight"].shape[0] - self.blank - 1
        self.symbols = 10

    # ---- sound to features
    def features(self, sound):
        w = self.w
        window, bank = w["preprocessor.featurizer.window"].astype("f4"), w["preprocessor.featurizer.fb"].astype("f4")
        bank = bank.reshape(bank.shape[-2:])
        n_fft, hop = 2 * (bank.shape[1] - 1), 160
        x = np.asarray(sound, "f4")
        x = np.concatenate([x[:1], x[1:] - 0.97 * x[:-1]])
        frames = len(x) // hop + 1  # as the model was trained: one more, and the edges mirrored
        side = (n_fft - len(window)) // 2
        full = np.pad(window, (side, n_fft - len(window) - side))
        x = np.pad(x, n_fft // 2, mode="reflect")
        cut = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::hop][:frames]
        power = np.abs(np.fft.rfft(cut * full, axis=1)).astype("f4") ** 2
        mel = np.log(power @ bank.T + 2.0 ** -24)
        return (mel - mel.mean(0)) / (mel.std(0, ddof=1) + 1e-5)

    # ---- features to the encoder's output
    def conv2d(self, name, x, groups=1):
        """Stride 2, kernel 3, padding 1. x: (channels, time, bins)."""
        k, b = self.w[name + ".weight"], self.w[name + ".bias"]
        x = np.pad(x, ((0, 0), (1, 1), (1, 1)))
        v = np.lib.stride_tricks.sliding_window_view(x, (3, 3), (1, 2))[:, ::2, ::2]
        if groups == 1:
            return np.einsum("itfkl,oikl->otf", v, k, optimize=True) + b[:, None, None]
        return np.einsum("ctfkl,ckl->ctf", v, k[:, 0], optimize=True) + b[:, None, None]

    def subsample(self, feats):
        p = "encoder.pre_encode."
        x = np.maximum(self.conv2d(p + "conv.0", feats[None]), 0)
        n = 2
        while f"{p}conv.{n}.weight" in self.w:
            x = self.conv2d(f"{p}conv.{n}", x, groups=len(x))
            k, b = self.w[f"{p}conv.{n + 1}.weight"][:, :, 0, 0], self.w[f"{p}conv.{n + 1}.bias"]
            x = np.maximum(np.tensordot(k, x, 1) + b[:, None, None], 0)
            n += 3
        c, t, f = x.shape
        return self.linear(p + "out", x.transpose(1, 0, 2).reshape(t, c * f))

    def linear(self, name, x):
        y = x @ self.w[name + ".weight"].T
        b = self.w.get(name + ".bias")
        return y if b is None else y + b

    def norm(self, name, x):
        m = x.mean(-1, keepdims=True)
        v = ((x - m) ** 2).mean(-1, keepdims=True)
        return (x - m) / np.sqrt(v + 1e-5) * self.w[name + ".weight"] + self.w[name + ".bias"]

    def attention(self, p, x, places):
        t, h, d = len(x), self.heads, self.width // self.heads
        q, k, v = (self.linear(p + n, x).reshape(t, h, d).transpose(1, 0, 2) for n in ("linear_q", "linear_k", "linear_v"))
        r = self.linear(p + "linear_pos", places).reshape(-1, h, d).transpose(1, 0, 2)
        content = (q + self.w[p + "pos_bias_u"][:, None]) @ k.transpose(0, 2, 1)
        place = (q + self.w[p + "pos_bias_v"][:, None]) @ r.transpose(0, 2, 1)
        i = np.arange(t)
        place = np.take_along_axis(place, np.broadcast_to((t - 1 - i[:, None] + i[None])[None], (h, t, t)), 2)
        s = (content + place) / math.sqrt(d)
        s = np.exp(s - s.max(-1, keepdims=True))
        s /= s.sum(-1, keepdims=True)
        return self.linear(p + "linear_out", (s @ v).transpose(1, 0, 2).reshape(t, -1))

    def pointwise(self, name, x):
        y = x @ self.w[name + ".weight"][:, :, 0].T
        b = self.w.get(name + ".bias")
        return y if b is None else y + b

    def convolution(self, p, x):
        x = self.pointwise(p + "pointwise_conv1", x)
        x = x[:, :self.width] * sigmoid(x[:, self.width:])
        k, b = self.w[p + "depthwise_conv.weight"][:, 0], self.w.get(p + "depthwise_conv.bias")
        n = k.shape[1]
        v = np.lib.stride_tricks.sliding_window_view(np.pad(x, ((n // 2, n // 2), (0, 0))), n, 0)
        x = np.einsum("tck,ck->tc", v, k, optimize=True)
        x = x if b is None else x + b
        q = p + "batch_norm."
        if q + "running_mean" in self.w:
            x = (x - self.w[q + "running_mean"]) / np.sqrt(self.w[q + "running_var"] + 1e-5) * self.w[q + "weight"] + self.w[q + "bias"]
        else:
            x = self.norm(p + "batch_norm", x)
        return self.pointwise(p + "pointwise_conv2", swish(x))

    def forward_block(self, p, x):
        return self.linear(p + "linear2", swish(self.linear(p + "linear1", x)))

    def encode(self, sound):
        x = (self.subsample(self.features(sound)) * self.scale).astype("f4")
        t, d = len(x), self.width
        where = np.arange(t - 1, -t, -1, dtype="f4")[:, None] * np.exp(np.arange(0, d, 2, dtype="f4") * -(math.log(10000.0) / d))
        places = np.empty((2 * t - 1, d), "f4")
        places[:, 0::2], places[:, 1::2] = np.sin(where), np.cos(where)
        for n in range(self.layers):
            p = f"encoder.layers.{n}."
            x = x + 0.5 * self.forward_block(p + "feed_forward1.", self.norm(p + "norm_feed_forward1", x))
            x = x + self.attention(p + "self_attn.", self.norm(p + "norm_self_att", x), places)
            x = x + self.convolution(p + "conv.", self.norm(p + "norm_conv", x))
            x = x + 0.5 * self.forward_block(p + "feed_forward2.", self.norm(p + "norm_feed_forward2", x))
            x = self.norm(p + "norm_out", x)
        return x

    # ---- encoder's output to words
    def spell(self, ids):
        return re.sub(r"\s+", " ", "".join(self.pieces[i] for i in ids).replace("\u2581", " ")).strip()

    def ctc(self, x):
        best = self.pointwise("ctc_decoder.decoder_layers.0", x).argmax(-1)
        return self.spell(int(i) for n, i in enumerate(best) if i != self.blank and (n == 0 or best[n - 1] != i))

    def lstm(self, x, state):
        w, new = self.w, []
        for n, (h, c) in enumerate(state):
            p = "decoder.prediction.dec_rnn.lstm."
            g = (w[f"{p}weight_ih_l{n}"] @ x + w[f"{p}bias_ih_l{n}"] + w[f"{p}weight_hh_l{n}"] @ h + w[f"{p}bias_hh_l{n}"]).reshape(4, -1)
            c = sigmoid(g[1]) * c + sigmoid(g[0]) * np.tanh(g[2])
            h = sigmoid(g[3]) * np.tanh(c)
            new.append((h, c))
            x = h
        return x, new

    def tdt(self, x):
        w = self.w
        heard = self.linear("joint.enc", x)
        size = w["decoder.prediction.dec_rnn.lstm.weight_hh_l0"].shape[1]
        depth = sum(k.startswith("decoder.prediction.dec_rnn.lstm.weight_ih_l") for k in w)
        embed = w["decoder.prediction.embed.weight"]
        out, state = self.lstm(np.zeros(embed.shape[1], "f4"), [(np.zeros(size, "f4"),) * 2] * depth)
        said, ids, t, here = self.linear("joint.pred", out), [], 0, 0
        while t < len(x):
            y = self.linear("joint.joint_net.2", np.maximum(heard[t] + said, 0))
            token = int(y[:self.blank + 1].argmax())
            step = int(y[self.blank + 1:].argmax()) if self.durations else int(token == self.blank)
            if token == self.blank:
                t, here = t + max(step, 1), 0
                continue
            ids.append(token)
            out, state = self.lstm(embed[token], state)
            said = self.linear("joint.pred", out)
            here = here + 1 if step == 0 else 0
            t += step
            if here >= self.symbols:
                t, here = t + 1, 0
        return self.spell(ids)

    def hear(self, sound):
        if len(sound) < RATE // 5:  # shorter than any word
            return {"tdt": "", "ctc": ""}
        x = self.encode(sound)
        return {"tdt": self.tdt(x), "ctc": self.ctc(x)}


def main(path):
    ear = Ear(path)
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        try:
            pcm = base64.b64decode(json.loads(line)["pcm"])
            said = ear.hear(np.frombuffer(pcm[:len(pcm) // 2 * 2], "<i2").astype("f4") / 32768)
        except Exception as e:  # one bad sound must not end the process
            said = {"error": f"{type(e).__name__}: {e}"}
        print(json.dumps(said), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
