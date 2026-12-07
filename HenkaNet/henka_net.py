"""
henka_net.py — сеть на Henkamono-нейронах.

Архитектура задаётся одним массивом: arch=[n_in, h1, h2, ..., n_out].
Обучение: (1+λ)-ES (random search без градиента).
Все параметры — в блоке __main__.
"""

from __future__ import annotations

import random

import numpy as np
from dataclasses import dataclass, field

from mr import Henkamono, initial_state


# ============================================================
# Нейрон
# ============================================================
@dataclass
class HenkaNeuron:
    """
    Один Henkamono-нейрон как функция активации.

    weights — веса входов (линейная комбинация перед активацией).
    bias    — смещение.
    conf1/conf2 — режим работы механизма.
    func/state  — гипероперация.
    max_iters   — лимит итераций (для стохастики).
    reset_between — сбрасывать ли состояние между вызовами.
    """
    n_inputs: int
    conf1: int = 0
    conf2: int = 1
    func: str = "NegTau"
    state: str = "NegTau"
    max_iters: int | None = 1000
    reset_between: bool = True
    weights: np.ndarray = field(default=None)
    bias: float = 0.0

    def __post_init__(self):
        if self.weights is None:
            self.weights = np.random.uniform(-1, 1, self.n_inputs)
        self._system = Henkamono(self.conf1, self.conf2, 3)
        self._system.add_blocks(3)
        self._reset_system()

    def _reset_system(self) -> None:
        # Начальное состояние: вход 0, состояния [1,0,1], выходы 0.
        self._system.init_blocks(initial_state(0.0, [1.0, 0.0, 1.0]))

    def forward(self, x: np.ndarray) -> float:
        z = float(np.dot(self.weights, x) + self.bias)
        # Приводим к [0,1] — Henkamono определён на этом отрезке.
        z = 1.0 / (1.0 + np.exp(-z))   # сигмоида только как «нормализатор»
        if self.reset_between:
            self._reset_system()
        self._system.blocks[0].input_a = z
        self._system.work(self.func, self.state, max_iters=self.max_iters)
        return self._system.henkamonoOutput


# ============================================================
# Слой
# ============================================================
class HenkaLayer:
    def __init__(self, n_in: int, n_out: int, **neuron_kwargs):
        self.neurons = [HenkaNeuron(n_in, **neuron_kwargs) for _ in range(n_out)]

    def forward(self, x: np.ndarray) -> np.ndarray:
        return np.array([n.forward(x) for n in self.neurons])


# ============================================================
# Сеть — архитектура одним массивом
# ============================================================
class HenkaNet:
    """
    arch — список размеров слоёв: [n_in, h1, ..., n_out].
    Примеры: [2, 2, 1], [2, 4, 1], [3, 8, 8, 2].
    """
    def __init__(self, arch: list[int], **neuron_kwargs):
        if len(arch) < 2:
            raise ValueError(f"arch должен содержать минимум 2 слоя, получено {arch}")
        if any(n <= 0 for n in arch):
            raise ValueError(f"все размеры слоёв должны быть > 0, получено {arch}")
        self.arch = list(arch)
        self.layers = [
            HenkaLayer(self.arch[i], self.arch[i + 1], **neuron_kwargs)
            for i in range(len(self.arch) - 1)
        ]

    def forward(self, x: np.ndarray) -> np.ndarray:
        for layer in self.layers:
            x = layer.forward(x)
        return x

    def n_params(self) -> int:
        return sum(
            len(n.weights) + 1
            for layer in self.layers for n in layer.neurons
        )

    def get_params(self) -> np.ndarray:
        return np.concatenate([
            np.concatenate([n.weights for n in layer.neurons] +
                           [np.array([n.bias for n in layer.neurons])])
            for layer in self.layers
        ])

    def set_params(self, params: np.ndarray) -> None:
        if len(params) != self.n_params():
            raise ValueError(
                f"ожидалось {self.n_params()} параметров, получено {len(params)}"
            )
        i = 0
        for layer in self.layers:
            for n in layer.neurons:
                k = len(n.weights)
                n.weights = params[i:i + k].copy()
                i += k
            for n in layer.neurons:
                n.bias = float(params[i])
                i += 1

    def __repr__(self) -> str:
        return f"HenkaNet(arch={self.arch}, params={self.n_params()})"


# ============================================================
# Обучение (1+λ)-ES
# ============================================================
def _evaluate(net: HenkaNet, X: np.ndarray, Y: np.ndarray) -> float:
    preds = np.array([net.forward(x)[0] for x in X])
    return float(np.mean((preds - Y) ** 2))


def train_xor(arch: list[int] = None,
              n_generations: int = 500,
              pop_size: int = 50,
              sigma: float = 0.3,
              target_loss: float = 0.01,
              seed: int | None = None,
              neuron_kwargs: dict | None = None,
              verbose: bool = True) -> HenkaNet:
    """
    Обучает сеть на XOR через (1+λ)-ES.

    arch          — архитектура, например [2, 2, 1]; None → [2, 4, 1].
    pop_size      — λ: сколько мутаций оценивать за генерацию.
    sigma         — std гауссова шума мутации.
    target_loss   — порог досрочной остановки.
    seed          — сид для воспроизводимости (None → энтропия).
    neuron_kwargs — параметры HenkaNeuron (conf1/conf2/func/state/...).
    """
    if arch is None:
        arch = [2, 4, 1]
    if len(arch) < 2:
        raise ValueError(f"arch должен содержать минимум 2 слоя, получено {arch}")
    if arch[0] != 2 or arch[-1] != 1:
        raise ValueError(f"для XOR нужна архитектура [2, ..., 1], получено {arch}")

    neuron_kwargs = neuron_kwargs or {}

    if seed is not None:
        np.random.seed(seed)
        random.seed(seed)

    X = np.array([[0., 0.], [0., 1.], [1., 0.], [1., 1.]])
    Y = np.array([0., 1., 1., 0.])

    if verbose:
        print(f"arch={arch}, params={HenkaNet(arch, **neuron_kwargs).n_params()}, "
              f"gens={n_generations}, lambda={pop_size}, sigma={sigma}")
        print(f"neuron_kwargs={neuron_kwargs}")

    net0 = HenkaNet(arch, **neuron_kwargs)
    best = net0.get_params()
    best_loss = _evaluate(net0, X, Y)
    if verbose:
        print(f"gen   0: loss={best_loss:.4f} (init)")

    for gen in range(1, n_generations + 1):
        improved = False
        for _ in range(pop_size):
            candidate = best + np.random.normal(0, sigma, size=best.shape)
            net = HenkaNet(arch, **neuron_kwargs)
            net.set_params(candidate)
            loss = _evaluate(net, X, Y)
            if loss < best_loss:
                best_loss = loss
                best = candidate
                improved = True
        if verbose and (improved or gen % 50 == 0):
            print(f"gen {gen:3d}: loss={best_loss:.4f}")
        if best_loss < target_loss:
            if verbose:
                print(f"остановка: loss={best_loss:.4f} < {target_loss} на gen {gen}")
            break

    net = HenkaNet(arch, **neuron_kwargs)
    net.set_params(best)
    if verbose:
        print(f"итог: arch={net.arch}, loss={best_loss:.4f}, "
              f"params={net.n_params()}")
    return net


# ============================================================
# Всё задаётся здесь
# ============================================================
if __name__ == "__main__":
    # --- архитектура ---
    ARCH = [2, 1, 1]          # [вход, скрытые..., выход]; можно [2,4,1], [2,8,8,1]

    # --- обучение (1+λ)-ES ---
    GENS       = 500
    POP_SIZE   = 50            # λ
    SIGMA      = 0.3
    TARGET     = 0.01
    SEED       = 42            # None → энтропия

    # --- параметры Henkamono-нейрона ---
    NEURON_KWARGS = dict(
        conf1=0,
        conf2=1,
        func="Sigmoid",
        state="Sigmoid",
        max_iters=1000,
        reset_between=True,
    )

    # --- запуск ---
    net = train_xor(
        arch=ARCH,
        n_generations=GENS,
        pop_size=POP_SIZE,
        sigma=SIGMA,
        target_loss=TARGET,
        seed=SEED,
        neuron_kwargs=NEURON_KWARGS,
        verbose=True,
    )

    # --- проверка ---
    X = np.array([[0., 0.], [0., 1.], [1., 0.], [1., 1.]])
    Y = np.array([0., 1., 1., 0.])
    print("\nпредсказания:")
    preds = []
    for x, y in zip(X, Y):
        p = float(net.forward(x)[0])
        preds.append(p)
        cls = 1 if p > 0.5 else 0
        mark = "ok" if cls == int(y) else "FAIL"
        print(f"  {x} → {p:.4f}  (ожидалось {y:.0f}, класс {cls}) [{mark}]")
    mse = float(np.mean((np.array(preds) - Y) ** 2))
    print(f"\nMSE = {mse:.4f}")