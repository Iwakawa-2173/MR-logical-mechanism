"""
mr.py — логический механизм на основе (M,R)-системы Розена.

Слои:
    Block       — данные + гипероперации (без I/O)
    Henkamono   — композиция блоков + детекция цикла (без I/O)
    printer     — вывод (отдельно от вычислений)
    init        — человеко-читаемая инициализация
    main        — настройка эксперимента

Внутренняя логика идентична C++-оригиналу:
    - порядок обхода i = 0..N-1 в send_values сохранён;
    - четыре режима conf1/conf2 без изменений;
    - henkamonoOutput = последний output на момент замыкания цикла.

Отличия от C++-оригинала (сознательные):
    - математика на math/random/numpy вместо самописных рядов;
    - init_blocks валидирует длину и инициализирует input_b;
    - work() принимает max_iters (None — без лимита) для стохастики;
    - snapshot() включает ВСЕ поля ВСЕХ блоков (input_a, input_b,
      state_of_block, output) — детекция цикла точная;
    - calc_prev_num удалён (не использовался, формула давала выход
      за границы при n = N-1);
    - добавлены новые гипероперации: NegConj, NegDis, NegXor,
      NegImp, NegNand, NegNor.

Семантика ролей a, b, c:
    a — первый аргумент (обычно state_of_block);
    b — второй аргумент (обычно input_a);
    c — управляющий параметр.

    Роли c НЕ унифицированы:
      * Старые (NegTau, ConPir) — c мигрирует:
          NegTau: apply → c = input_a, change → c = input_b;
          ConPir: c = state_of_block (и это причина вырождения);
      * Новые (NegConj, NegDis, NegXor, NegImp, NegNand, NegNor) —
        c = input_b везде (единый шаблон |c − f(a, b)|);
      * RndBern — НЕ гипероперация (стохастическая функция, c нет);
      * RndBernSC — смешанная, c = input_a в apply, change отсутствует.
"""

from __future__ import annotations

import math
import random
import sys
import time
from dataclasses import dataclass, field
from typing import Iterable, Sequence, TextIO

import numpy as np


# ============================================================
# 1. random_utils — стохастика на stdlib + numpy
# ============================================================
_rng = np.random.default_rng()


def RandomUniform(min_v: float, max_v: float) -> float:
    return random.uniform(min_v, max_v)


def RandomBernoulli(p: float) -> float:
    return 1.0 if RandomUniform(0.0, 1.0) < p else 0.0


def RandomPoisson(lam: float) -> float:
    # numpy корректно работает при больших lambda и не зацикливается.
    return float(_rng.poisson(lam))


def RandomNormal(mean: float, stddev: float) -> float:
    return random.gauss(mean, stddev)


# ============================================================
# 2. Block — данные + гипероперации, без I/O
# ============================================================
@dataclass
class Block:
    input_a: float = 0.0
    input_b: float = 0.0
    state_of_block: float = 0.0
    output: float = 0.0

    # ========================================================
    # Гипероперации: явные роли a, b, c
    # ========================================================
    #
    # Исправленная семантика:
    #   Вне зависимости от арности гипероперации все её входы - то, что идёт на вход блока - input_a.
    #   Аргументы функции (a, b) - вход блока!
    #   iput_a — вход блока!
    #   iput_b — управляющий вход! Он меняет управляющий параметр c функци, который является состоянием блока state_of_block!
    #   c — управляющий параметр функции, который для применения к input_a блока (apply) - его состояние, 
    #   а при изменении блока (change) определяется через управляющий input_b!
    #
    # ========================================================

    # --- NegTau: c = input_a (apply), c = input_b (change) ---
    def apply_NegTau(self) -> None:
        a = self.input_a
        c = self.state_of_block
        self.output = abs(a - c)

    def change_NegTau(self) -> None:
        # state обновляется по управляющему input_b
        a = self.state_of_block
        c = self.input_b
        self.state_of_block = abs(a - c)

    # --- ConPir: c = state_of_block (причина вырождения в 0) ---
    def apply_ConPir(self) -> None:
        a = self.input_a
        b = self.input_a
        c = self.state_of_block
        self.output = abs((c - a) * (c - b))

    def change_ConPir(self) -> None:
        a = self.state_of_block
        b = self.state_of_block
        c = self.input_b
        self.state_of_block = abs((c - a) * (c - b))

    # --- RndBern: НЕ гипероперация, стохастическая функция (т.к. один аргумент, исключение из семантики - договорённость!) ---
    def apply_RndBern(self) -> None:
        a = self.input_a
        self.output = RandomBernoulli(a)

    def change_RndBern(self) -> None:
        a = self.input_b
        self.state_of_block = RandomBernoulli(a)

    # --- RndBernSC: смешанная, c = input_a в apply ---
    def apply_RndBernSC(self) -> None:
        a = self.input_a
        c = self.state_of_block
        self.output = abs(a - RandomBernoulli(c))
        
    def change_RndBernSC(self) -> None:
        a = self.state_of_block
        c = self.input_b
        self.state_of_block = abs(a - RandomBernoulli(c))

    # ========================================================
    # Новые гипероперации: H(a, b, c) = |c − f(a, b)|
    # Обобщение NegTau: |a − c| → |c − f(a, b)|.
    # ========================================================

    # --- NegConj: c=1 → NAND, c=0 → AND ---
    def apply_NegConj(self) -> None:
        a = self.input_a
        b = self.input_a
        c = self.state_of_block
        self.output = abs(c - a * b)

    def change_NegConj(self) -> None:
        a = self.state_of_block
        b = self.state_of_block
        c = self.input_b
        self.state_of_block = abs(c - a * b)

    # --- NegDis: c=1 → NOR, c=0 → OR ---
    def apply_NegDis(self) -> None:
        a = self.input_a
        b = self.input_a
        c = self.state_of_block
        or_ = a + b - a * b
        self.output = abs(c - or_)

    def change_NegDis(self) -> None:
        a = self.state_of_block
        b = self.state_of_block
        c = self.input_b
        or_ = a + b - a * b
        self.state_of_block = abs(c - or_)

    # --- NegXor: c=1 → equivalence, c=0 → XOR ---
    def apply_NegXor(self) -> None:
        a = self.input_a
        b = self.input_a
        c = self.state_of_block
        xor = a + b - 2.0 * a * b
        self.output = abs(c - xor)

    def change_NegXor(self) -> None:
        a = self.state_of_block
        b = self.state_of_block
        c = self.input_b
        xor = a + b - 2.0 * a * b
        self.state_of_block = abs(c - xor)

    # --- NegImp: c=1 → anti-imp, c=0 → imp ---
    def apply_NegImp(self) -> None:
        a = self.input_a
        b = self.input_a
        c = self.state_of_block
        imp = 1.0 - a + a * b
        self.output = abs(c - imp)

    def change_NegImp(self) -> None:
        a = self.state_of_block
        b = self.state_of_block
        c = self.input_b
        imp = 1.0 - a + a * b
        self.state_of_block = abs(c - imp)

    # --- NegNand: c=1 → AND, c=0 → NAND ---
    def apply_NegNand(self) -> None:
        a = self.input_a
        b = self.input_a
        c = self.state_of_block
        nand = 1.0 - a * b
        self.output = abs(c - nand)

    def change_NegNand(self) -> None:
        a = self.state_of_block
        b = self.state_of_block
        c = self.input_b
        nand = 1.0 - a * b
        self.state_of_block = abs(c - nand)

    # --- NegNor: c=1 → OR, c=0 → NOR ---
    def apply_NegNor(self) -> None:
        a = self.input_a
        b = self.input_a
        c = self.state_of_block
        nor = (1.0 - a) * (1.0 - b)
        self.output = abs(c - nor)

    def change_NegNor(self) -> None:
        a = self.state_of_block
        b = self.state_of_block
        c = self.input_b
        nor = (1.0 - a) * (1.0 - b)
        self.state_of_block = abs(c - nor)
        
    def apply_Sigmoid(self):
        a = self.input_a
        c = self.state_of_block
        self.output = 1.0 / (1.0 + math.exp(-(c - a)))

    def change_Sigmoid(self):
        a = self.state_of_block
        c = self.input_b
        self.state_of_block = 1.0 / (1.0 + math.exp(-(c - a)))

    # ========================================================
    # Диспетчеризация
    # ========================================================
    def logical_function(self, func_name: str) -> None:
        if func_name == "NegTau":
            self.apply_NegTau()
        elif func_name == "ConPir":
            self.apply_ConPir()
        elif func_name == "RndBern":
            self.apply_RndBern()
        elif func_name == "RndBernSC":
            self.apply_RndBernSC()
        # --- новые ---
        elif func_name == "NegConj":
            self.apply_NegConj()
        elif func_name == "NegDis":
            self.apply_NegDis()
        elif func_name == "NegXor":
            self.apply_NegXor()
        elif func_name == "NegImp":
            self.apply_NegImp()
        elif func_name == "NegNand":
            self.apply_NegNand()
        elif func_name == "NegNor":
            self.apply_NegNor()
        elif func_name == "Sigmoid":
            self.apply_Sigmoid()

    def change_state(self, state_name: str) -> None:
        if state_name == "NegTau":
            self.change_NegTau()
        elif state_name == "ConPir":
            self.change_ConPir()
        elif state_name == "RndBern":
            self.change_RndBern()
        elif state_name == "RndBernSC":
            self.change_RndBernSC()
        # --- новые ---
        elif state_name == "NegConj":
            self.change_NegConj()
        elif state_name == "NegDis":
            self.change_NegDis()
        elif state_name == "NegXor":
            self.change_NegXor()
        elif state_name == "NegImp":
            self.change_NegImp()
        elif state_name == "NegNand":
            self.change_NegNand()
        elif state_name == "NegNor":
            self.change_NegNor()
        elif state_name == "Sigmoid":
            self.change_Sigmoid()


# ============================================================
# 3. Henkamono — композиция + детекция цикла, без I/O
# ============================================================
class Henkamono:
    def __init__(self, conf1: int = 0, conf2: int = 1, count_of_blocks: int = 3):
        self.conf1 = conf1
        self.conf2 = conf2
        self.count_of_blocks = count_of_blocks
        self.blocks: list[Block] = []
        self.henkamonoOutput: float = 0.0

    # --- сборка ---
    def add_block(self, input_a: float, input_b: float,
                  state_of_block: float, output: float) -> None:
        self.blocks.append(Block(input_a, input_b, state_of_block, output))

    def add_blocks(self, count_of_blocks: int) -> None:
        for _ in range(count_of_blocks):
            self.blocks.append(Block())

    def init_blocks(self, init_state: Sequence[float]) -> None:
        """
        Формат: [input_a, input_b, state0, out0, state1, out1, ...]
        — длина 2 + 2*N. input_b инициализируется явно (раньше
        стартовал с 0.0, что могло влиять на первый такт).
        """
        expected = 2 + 2 * len(self.blocks)
        if len(init_state) != expected:
            raise ValueError(
                f"init_state должен иметь длину {expected} "
                f"(2 + 2*{len(self.blocks)}), получено {len(init_state)}"
            )
        self.blocks[0].input_a = init_state[0]
        self.blocks[0].input_b = init_state[1]
        for i in range(len(self.blocks)):
            pos = 2 + i * 2
            self.blocks[i].state_of_block = init_state[pos]
            self.blocks[i].output = init_state[pos + 1]

    # --- индексация (формулы сохранены как в C++) ---
    # calc_prev_num удалён: не использовался, а при n = N-1 давал N
    # (выход за границы списка blocks).
    def calc_next_num(self, n: int) -> int:
        return (n + (self.count_of_blocks - 1)) % self.count_of_blocks

    # --- пересылки ---
    def send_values(self, i: int) -> None:
        self.blocks[self.calc_next_num(i)].input_b = self.blocks[i].output
        self.blocks[(i + 1) % self.count_of_blocks].input_a = self.blocks[i].output

    def send_change_value(self, i: int) -> None:
        self.blocks[self.calc_next_num(i)].input_b = self.blocks[i].output

    def send_processing_value(self, i: int) -> None:
        self.blocks[(i + 1) % self.count_of_blocks].input_a = self.blocks[i].output

    # --- один такт в каждом из четырёх режимов ---
    def work_change(self, func_name: str, state_name: str) -> None:
        for i in range(self.count_of_blocks):
            self.blocks[i].logical_function(func_name)
            self.send_values(i)
        for i in range(self.count_of_blocks):
            self.blocks[i].change_state(state_name)

    def change_work(self, func_name: str, state_name: str) -> None:
        for i in range(self.count_of_blocks):
            self.send_change_value(i)
        for i in range(self.count_of_blocks):
            self.blocks[i].change_state(state_name)
        for i in range(self.count_of_blocks):
            self.blocks[i].logical_function(func_name)
            self.send_values(i)

    def work_and_change(self, func_name: str, state_name: str) -> None:
        for i in range(self.count_of_blocks):
            self.blocks[i].logical_function(func_name)
            self.send_values(i)
            self.blocks[self.calc_next_num(i)].change_state(state_name)

    def step(self, func_name: str, state_name: str) -> None:
        if (self.conf1 == 0) and (self.conf2 == 0):
            pass
        elif (self.conf1 == 0) and (self.conf2 == 1):
            self.work_change(func_name, state_name)
        elif (self.conf1 == 1) and (self.conf2 == 0):
            self.change_work(func_name, state_name)
        elif (self.conf1 == 1) and (self.conf2 == 1):
            self.work_and_change(func_name, state_name)

    # --- снимок ВСЕЙ системы: все поля всех блоков ---
    def snapshot(self) -> tuple[float, ...]:
        """
        Полный снимок: для каждого блока — (input_a, input_b,
        state_of_block, output). Детекция цикла точная: повтор
        снимка ⟺ повтор состояния системы.

        Ранее снимок включал только input_a первого блока и
        (state, output) всех блоков — input_b и input_a блоков
        2..N-1 не учитывались, что могло приводить к ложным
        замыканиям цикла (например, для NegTau при conf=(0,1),
        где input_b влияет на state через change_NegTau).
        """
        parts: list[float] = []
        for b in self.blocks:
            parts.append(b.input_a)
            parts.append(b.input_b)
            parts.append(b.state_of_block)
            parts.append(b.output)
        return tuple(parts)

    # --- главный цикл: без печати, возвращает историю ---
    def work(self, func_name: str, state_name: str,
             max_iters: int | None = None) -> list[tuple[float, ...]]:
        """
        Крутит step() до первого повтора состояния.
        max_iters: None — без лимита (детерминированный режим);
                   int  — предел итераций (для стохастики).
        """
        history: list[tuple[float, ...]] = []
        seen: set[tuple[float, ...]] = set()
        while True:
            if max_iters is not None and len(history) >= max_iters:
                break
            current = self.snapshot()
            if current in seen:
                break
            seen.add(current)
            history.append(current)
            self.step(func_name, state_name)
        self.henkamonoOutput = history[-1][-1] if history else 0.0
        return history


# ============================================================
# 4. printer — вывод, отдельно от вычислений
# ============================================================
class NullPrinter:
    """Ничего не печатает."""
    def print_initial(self, system: Henkamono) -> None: ...
    def print_step(self, system: Henkamono, iteration: int) -> None: ...


@dataclass
class StatePrinter:
    """
    Печать состояния после каждого такта.

    fields: подмножество {"a","b","f","o"}
        a = input_a первого блока
        b = input_b каждого блока
        f = state_of_block каждого блока
        o = output каждого блока
    """
    fields: frozenset[str] = frozenset({"a", "f", "o"})
    float_fmt: str = "g"
    header: bool = False
    iteration: bool = False
    stream: TextIO = sys.stderr
    _header_printed: bool = field(default=False, init=False)

    def _fmt(self, x: float) -> str:
        return format(float(x), self.float_fmt)

    def _columns(self, system: Henkamono) -> list[str]:
        cols: list[str] = []
        if self.iteration:
            cols.append("t")
        if "a" in self.fields and system.blocks:
            cols.append("A")
        for i in range(len(system.blocks)):
            if "b" in self.fields: cols.append(f"B{i+1}")
            if "f" in self.fields: cols.append(f"f*{i+1}")
            if "o" in self.fields: cols.append(f"f{i+1}")
        return cols

    def _values(self, system: Henkamono, iteration: int | None) -> list[str]:
        vals: list[str] = []
        if self.iteration:
            vals.append(str(iteration if iteration is not None else 0))
        if "a" in self.fields and system.blocks:
            vals.append(self._fmt(system.blocks[0].input_a))
        for b in system.blocks:
            if "b" in self.fields: vals.append(self._fmt(b.input_b))
            if "f" in self.fields: vals.append(self._fmt(b.state_of_block))
            if "o" in self.fields: vals.append(self._fmt(b.output))
        return vals

    def _print(self, system: Henkamono, iteration: int | None) -> None:
        if self.header and not self._header_printed:
            print(" ".join(self._columns(system)), file=self.stream)
            self._header_printed = True
        print(" ".join(self._values(system, iteration)), file=self.stream)

    def print_initial(self, system: Henkamono) -> None:
        self._print(system, 0)

    def print_step(self, system: Henkamono, iteration: int) -> None:
        self._print(system, iteration)


@dataclass
class HistoryPrinter:
    """Печатает историю, возвращённую Henkamono.work()."""
    float_fmt: str = "g"
    stream: TextIO = sys.stderr

    def print_history(self, history: Iterable[tuple[float, ...]]) -> None:
        for state in history:
            print(" ".join(format(float(x), self.float_fmt) for x in state),
                  file=self.stream)


# ============================================================
# 5. init — человеко-читаемая инициализация
# ============================================================
def init_from_blocks(input_a: float,
                     input_b: float,
                     states: Sequence[float],
                     outputs: Sequence[float] | None = None
                     ) -> list[float]:
    """
    input_a — вход «на приём» первого блока.
    input_b — вход «на управление» первого блока.
    states  — состояния блоков [s0, s1, ..., s_{N-1}].
    outputs — выходы блоков; None → все нули.

    Возвращает плоский вектор [input_a, input_b, s0, o0, s1, o1, ...].
    """
    n = len(states)
    if outputs is None:
        outputs = [0.0] * n
    if len(outputs) != n:
        raise ValueError(
            f"states и outputs должны быть одной длины: "
            f"{len(states)} vs {len(outputs)}"
        )
    flat: list[float] = [float(input_a), float(input_b)]
    for s, o in zip(states, outputs):
        flat.append(float(s))
        flat.append(float(o))
    return flat


def initial_state(input_a: float,
                  states: Sequence[float],
                  input_b: float = 0.0) -> list[float]:
    """Все выходы — нули; input_b по умолчанию 0.0."""
    return init_from_blocks(input_a, input_b, states)


def init_from_block_specs(input_a: float,
                          specs: Sequence[tuple[float, float] | float],
                          input_b: float = 0.0) -> list[float]:
    """
    specs[i] — либо число (state, output=0),
    либо пара (state, output).
    """
    states: list[float] = []
    outputs: list[float] = []
    for spec in specs:
        if isinstance(spec, tuple):
            s, o = spec
        else:
            s, o = spec, 0.0
        states.append(float(s))
        outputs.append(float(o))
    return init_from_blocks(input_a, input_b, states, outputs)


# ============================================================
# 6. main — единственное место, где решается, что печатать
# ============================================================
def main() -> None:
    t0 = time.perf_counter()
    random.seed(42)          # воспроизводимость; None → энтропия
    _rng.bit_generator.state = np.random.PCG64(42).state  # для numpy-пуассона

    # === НАСТРОЙКА ЭКСПЕРИМЕНТА ===
    conf1 = 0
    conf2 = 1
    blocks = 3
    func = "NegTau"
    state = "NegTau"

    # --- ЧТО ПЕЧАТАТЬ ---
    show_fields = frozenset({"a", "f"})
    show_format = ".3f"
    show_header = True
    show_iter   = True
    show_stream = sys.stdout

    printer = StatePrinter(
        fields=show_fields,
        float_fmt=show_format,
        header=show_header,
        iteration=show_iter,
        stream=show_stream,
    )

    # --- НАЧАЛЬНОЕ СОСТОЯНИЕ ---
    # Вход a = 1, вход b = 0, состояния = [1, 0, 1], выходы = [0, 0, 0].
    init = initial_state(input_a=1.0, states=[1.0, 0.0, 1.0], input_b=0.0)

    # === ЗАПУСК ===
    system = Henkamono(conf1, conf2, blocks)
    system.add_blocks(blocks)
    system.init_blocks(init)

    # Пошаговая печать через printer.
    # Для детерминированного режима max_iters=None (без лимита).
    # Для стохастики поставьте, например, max_iters=10_000.
    max_iters: int | None = None

    seen: set[tuple[float, ...]] = set()
    iteration = 0
    printer.print_initial(system)
    while True:
        if max_iters is not None and iteration >= max_iters:
            break
        current = system.snapshot()
        if current in seen:
            break
        seen.add(current)
        system.step(func, state)
        iteration += 1
        printer.print_step(system, iteration)

    print(f"Шагов до цикла: {iteration + 1}")
    print(f"Time = {time.perf_counter() - t0:.6f} seconds", file=sys.stderr)


if __name__ == "__main__":
    main()