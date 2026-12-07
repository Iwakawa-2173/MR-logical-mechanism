"""
run_tests.py — автоматический прогон серии тестов HenkaNet на XOR.

Импортирует train_xor из henka_net.py, прогоняет список конфигураций,
пишет весь вывод в файл (и в консоль).

Запуск:
    python run_tests.py
    python run_tests.py --out my_log.txt
"""

from __future__ import annotations

import argparse
import io
import sys
import time
import traceback
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from typing import Any

import numpy as np

# Импортируем из henka_net — __main__ не выполнится (guard).
from henka_net import HenkaNet, train_xor


# ============================================================
# Описание одного теста
# ============================================================
@dataclass
class TestCase:
    name: str                       # короткое имя для лога
    arch: list[int]                 # архитектура
    neuron_kwargs: dict[str, Any]  # параметры HenkaNeuron
    gens: int = 500
    pop_size: int = 50
    sigma: float = 0.3
    target: float = 0.01
    seed: int = 42


# ============================================================
# Список тестов
# ============================================================
def build_test_cases() -> list[TestCase]:
    """Формирует серию A (базовые) + серию B (новые гипероперации)."""

    base = dict(conf1=0, conf2=1, max_iters=1000, reset_between=True)

    def nk(func: str, state: str | None = None) -> dict[str, Any]:
        return dict(base, func=func, state=state or func)

    cases: list[TestCase] = []
    
    for arch in ([2,1,1], [2,2,1], [2,3,1]):
        cases.append(TestCase(
            name=f"C_Sigmoid_{'x'.join(map(str, arch))}",
            arch=arch,
            neuron_kwargs=nk("Sigmoid"),
        ))
    
    """
    # --- Серия A: базовые гипероперации, NegTau по архитектурам ---
    for arch in ([2, 1], [2, 1, 1], [2, 2, 1], [2, 3, 1], [2, 4, 1]):
        cases.append(TestCase(
            name=f"A_NegTau_{'x'.join(map(str, arch))}",
            arch=arch,
            neuron_kwargs=nk("NegTau"),
        ))

    # --- Серия A: ConPir на [2,2,1] и [2,3,1] (проверить новую диагональ) ---
    for arch in ([2, 2, 1], [2, 3, 1]):
        cases.append(TestCase(
            name=f"A_ConPir_{'x'.join(map(str, arch))}",
            arch=arch,
            neuron_kwargs=nk("ConPir"),
        ))
    
    # --- Серия B: новые гипероперации на [2,2,1] ---
    for func in ("NegConj", "NegDis", "NegXor", "NegImp", "NegNand", "NegNor"):
        cases.append(TestCase(
            name=f"B_{func}_2x2x1",
            arch=[2, 2, 1],
            neuron_kwargs=nk(func),
        ))

    # --- Серия B: самые интересные — ещё и на [2,3,1] ---
    for func in ("NegXor", "NegDis"):
        cases.append(TestCase(
            name=f"B_{func}_2x3x1",
            arch=[2, 3, 1],
            neuron_kwargs=nk(func),
        ))
    """
    return cases

# ============================================================
# Один прогон с перехватом вывода
# ============================================================
def run_one(case: TestCase) -> dict[str, Any]:
    """
    Запускает train_xor для одного TestCase.
    Возвращает dict с результатом: loss, предсказания, MSE, время.
    Весь stdout train_xor перехватывается и возвращается как текст.
    """
    buf = io.StringIO()
    t0 = time.perf_counter()
    error: str | None = None
    net: HenkaNet | None = None
    try:
        with redirect_stdout(buf):
            net = train_xor(
                arch=case.arch,
                n_generations=case.gens,
                pop_size=case.pop_size,
                sigma=case.sigma,
                target_loss=case.target,
                seed=case.seed,
                neuron_kwargs=case.neuron_kwargs,
                verbose=True,
            )
    except KeyboardInterrupt:
        raise
    except Exception:
        error = traceback.format_exc()
    elapsed = time.perf_counter() - t0

    result: dict[str, Any] = {
        "name": case.name,
        "arch": case.arch,
        "func": case.neuron_kwargs.get("func"),
        "loss": None,
        "mse": None,
        "preds": None,
        "elapsed_s": elapsed,
        "error": error,
        "log": buf.getvalue(),
    }

    if net is not None and error is None:
        X = np.array([[0., 0.], [0., 1.], [1., 0.], [1., 1.]])
        Y = np.array([0., 1., 1., 0.])
        preds = [float(net.forward(x)[0]) for x in X]
        mse = float(np.mean((np.array(preds) - Y) ** 2))
        # best_loss — последняя строка "итог: ... loss=..."
        loss = None
        for line in reversed(result["log"].splitlines()):
            if line.startswith("итог:") and "loss=" in line:
                try:
                    loss = float(line.split("loss=")[1].split(",")[0])
                except (IndexError, ValueError):
                    pass
                break
        result.update({
            "loss": loss,
            "mse": mse,
            "preds": preds,
        })

    return result


# ============================================================
# Форматирование сводки
# ============================================================
def format_summary(results: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    lines.append("")
    lines.append("=" * 90)
    lines.append("СВОДКА")
    lines.append("=" * 90)
    header = f"{'name':<28} {'arch':<12} {'loss':>8} {'mse':>8} {'time':>7}  preds"
    lines.append(header)
    lines.append("-" * 90)
    for r in results:
        arch_str = "x".join(map(str, r["arch"]))
        loss_str = f"{r['loss']:.4f}" if r["loss"] is not None else "—"
        mse_str = f"{r['mse']:.4f}" if r["mse"] is not None else "—"
        time_str = f"{r['elapsed_s']:.1f}s"
        if r["preds"] is not None:
            preds_str = " ".join(f"{p:.3f}" for p in r["preds"])
        elif r["error"]:
            preds_str = "ERROR"
        else:
            preds_str = "—"
        lines.append(
            f"{r['name']:<28} {arch_str:<12} {loss_str:>8} {mse_str:>8} "
            f"{time_str:>7}  {preds_str}"
        )
    lines.append("-" * 90)

    # Итоги по успеху (loss < 0.01)
    ok = [r for r in results if r["loss"] is not None and r["loss"] < 0.01]
    fail = [r for r in results if r["loss"] is None or r["loss"] >= 0.01]
    lines.append(f"Успешно (loss < 0.01): {len(ok)} / {len(results)}")
    if ok:
        lines.append("  " + ", ".join(r["name"] for r in ok))
    if fail:
        lines.append("Не успешно:")
        for r in fail:
            why = "ERROR" if r["error"] else f"loss={r['loss']:.4f}"
            lines.append(f"  {r['name']}: {why}")
    lines.append("=" * 90)
    return "\n".join(lines)


# ============================================================
# main
# ============================================================
def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Прогон серии тестов HenkaNet на XOR.")
    parser.add_argument("--out", default="test_log.txt",
                        help="файл для лога (по умолчанию test_log.txt)")
    parser.add_argument("--only", default=None,
                        help="фильтр по имени (подстрока), напр. 'NegXor'")
    args = parser.parse_args(argv)

    cases = build_test_cases()
    if args.only:
        cases = [c for c in cases if args.only.lower() in c.name.lower()]
        if not cases:
            print(f"Нет тестов, содержащих {args.only!r}", file=sys.stderr)
            sys.exit(1)

    print(f"Тестов: {len(cases)}. Лог → {args.out}")

    results: list[dict[str, Any]] = []
    t_all = time.perf_counter()

    with open(args.out, "w", encoding="utf-8") as f:
        f.write(f"# HenkaNet XOR test log\n")
        f.write(f"# started: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"# tests: {len(cases)}\n\n")

        for i, case in enumerate(cases, 1):
            head = (
                f"\n{'#' * 90}\n"
                f"# [{i}/{len(cases)}] {case.name}\n"
                f"# arch={case.arch}  func={case.neuron_kwargs.get('func')}  "
                f"gens={case.gens}  lambda={case.pop_size}  sigma={case.sigma}  "
                f"seed={case.seed}\n"
                f"{'#' * 90}\n"
            )
            print(head, end="")
            f.write(head)
            f.flush()

            try:
                r = run_one(case)
            except KeyboardInterrupt:
                f.write("\n# ПРЕРВАНО пользователем\n")
                print("\nПрервано.", file=sys.stderr)
                break

            # лог train_xor
            f.write(r["log"])
            f.flush()

            # предсказания и MSE
            if r["preds"] is not None:
                X = np.array([[0., 0.], [0., 1.], [1., 0.], [1., 1.]])
                Y = np.array([0., 1., 1., 0.])
                f.write("\nпредсказания:\n")
                for x, y, p in zip(X, Y, r["preds"]):
                    cls = 1 if p > 0.5 else 0
                    mark = "ok" if cls == int(y) else "FAIL"
                    f.write(f"  {x} → {p:.4f}  (ожидалось {y:.0f}, "
                            f"класс {cls}) [{mark}]\n")
                f.write(f"\nMSE = {r['mse']:.4f}\n")
                f.write(f"время: {r['elapsed_s']:.2f}s\n")

            if r["error"]:
                f.write("\nОШИБКА:\n")
                f.write(r["error"])
                f.write("\n")

            f.flush()
            results.append(r)

        # сводка
        summary = format_summary(results)
        f.write(summary)
        f.write(f"\n# total: {time.perf_counter() - t_all:.1f}s\n")
        print(summary)

    print(f"\nГотово за {time.perf_counter() - t_all:.1f}s. Лог: {args.out}")


if __name__ == "__main__":
    main()