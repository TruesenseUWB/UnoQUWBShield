from __future__ import annotations

import math

from rtls.models import Position, PositionResult, TdoaProblem


class TdoaSolver:
    def __init__(
        self,
        max_iterations: int = 100,
        step_tolerance: float = 1e-9,
        initial_damping: float = 1e-3,
        max_rms_m: float = 2.0,
    ) -> None:
        self._max_iterations = max_iterations
        self._step_tolerance = step_tolerance
        self._initial_damping = initial_damping
        self._max_rms_m = max_rms_m

    def solve(self, problem: TdoaProblem) -> PositionResult | None:
        if problem.dimension == 2.5 and problem.z_min != problem.z_max:
            return self._solve_bounded_z(problem)
        return self._solve_iterative(problem)

    def _solve_bounded_z(self, problem: TdoaProblem) -> PositionResult | None:
        assert problem.z_min is not None and problem.z_max is not None
        free_result = self._solve_iterative(
            TdoaProblem(
                3,
                problem.leader,
                problem.observations,
                problem.initial_guess,
            )
        )
        if free_result is not None and problem.z_min <= free_result.position.z <= problem.z_max:
            return free_result

        candidates: list[PositionResult] = []
        boundary_values = (problem.z_min, problem.z_max)
        if free_result is not None:
            nearest = min(boundary_values, key=lambda value: abs(value - free_result.position.z))
            boundary_values = (nearest, *(value for value in boundary_values if value != nearest))
        for z in boundary_values:
            result = self._solve_iterative(
                TdoaProblem(
                    2.5,
                    problem.leader,
                    problem.observations,
                    problem.initial_guess,
                    z,
                    z,
                )
            )
            if result is not None:
                candidates.append(result)
        return min(candidates, key=lambda result: result.rms_m) if candidates else None

    def _solve_iterative(self, problem: TdoaProblem) -> PositionResult | None:
        dimensions = _solver_dimensions(problem)
        if len(problem.observations) < dimensions:
            return None

        point = _constrain_point(problem, self._initial_point(problem))
        damping = self._initial_damping
        residuals, jacobian = self._evaluate(problem, point)
        cost = self._cost(residuals)
        if not math.isfinite(cost):
            return None

        for iteration in range(1, self._max_iterations + 1):
            normal, gradient = self._normal_equations(jacobian, residuals, dimensions)
            for axis in range(dimensions):
                normal[axis][axis] += damping

            step = _solve_linear(normal, [-value for value in gradient])
            if step is None:
                damping *= 10.0
                continue

            candidate = _constrain_point(problem, [point[axis] + step[axis] for axis in range(dimensions)])
            step_size = math.sqrt(sum((candidate[axis] - point[axis]) ** 2 for axis in range(dimensions)))
            if step_size <= self._step_tolerance:
                return self._acceptable_result(problem, point, residuals, iteration)

            candidate_residuals, candidate_jacobian = self._evaluate(problem, candidate)
            candidate_cost = self._cost(candidate_residuals)

            if math.isfinite(candidate_cost) and candidate_cost < cost:
                point = candidate
                residuals = candidate_residuals
                jacobian = candidate_jacobian
                cost = candidate_cost
                damping = max(damping / 3.0, 1e-12)
            else:
                damping *= 10.0

        return None

    @staticmethod
    def _initial_point(problem: TdoaProblem) -> list[float]:
        if problem.initial_guess is not None:
            source = problem.initial_guess
            return [source.x, source.y] if problem.dimension == 2 else [source.x, source.y, source.z]

        positions = [problem.leader, *(item.anchor for item in problem.observations)]
        return [
            sum(getattr(position, axis) for position in positions) / len(positions)
            for axis in ("x", "y", "z")[: _solver_dimensions(problem)]
        ]

    @staticmethod
    def _evaluate(problem: TdoaProblem, point: list[float]) -> tuple[list[float], list[list[float]]]:
        dimensions = _solver_dimensions(problem)
        point3 = _point3(problem, point)
        axes = 2 if problem.dimension == 2 else 3
        leader = (problem.leader.x, problem.leader.y, problem.leader.z)
        leader_delta3 = [point3[axis] - leader[axis] for axis in range(axes)]
        leader_distance = max(math.sqrt(sum(value * value for value in leader_delta3)), 1e-12)

        residuals: list[float] = []
        jacobian: list[list[float]] = []
        for observation in problem.observations:
            anchor = (observation.anchor.x, observation.anchor.y, observation.anchor.z)
            anchor_delta3 = [point3[axis] - anchor[axis] for axis in range(axes)]
            anchor_distance = max(math.sqrt(sum(value * value for value in anchor_delta3)), 1e-12)
            residuals.append(
                leader_distance - anchor_distance - observation.range_difference_m
            )
            jacobian.append(
                [
                    leader_delta3[axis] / leader_distance
                    - anchor_delta3[axis] / anchor_distance
                    for axis in range(dimensions)
                ]
            )
        return residuals, jacobian

    @staticmethod
    def _normal_equations(
        jacobian: list[list[float]], residuals: list[float], dimensions: int
    ) -> tuple[list[list[float]], list[float]]:
        normal = [[0.0] * dimensions for _ in range(dimensions)]
        gradient = [0.0] * dimensions
        for row, residual in zip(jacobian, residuals, strict=True):
            for left in range(dimensions):
                gradient[left] += row[left] * residual
                for right in range(dimensions):
                    normal[left][right] += row[left] * row[right]
        return normal, gradient

    @staticmethod
    def _cost(residuals: list[float]) -> float:
        return sum(value * value for value in residuals)

    def _acceptable_result(
        self,
        problem: TdoaProblem,
        point: list[float],
        residuals: list[float],
        iterations: int,
    ) -> PositionResult | None:
        if not all(math.isfinite(value) for value in point):
            return None
        rms = math.sqrt(sum(value * value for value in residuals) / len(residuals))
        if not math.isfinite(rms) or rms > self._max_rms_m:
            return None
        if problem.dimension == 2:
            z = 0.0
        elif _solver_dimensions(problem) == 2:
            assert problem.z_min is not None
            z = problem.z_min
        else:
            z = point[2]
        return PositionResult(Position(point[0], point[1], z), rms, iterations)


def _solver_dimensions(problem: TdoaProblem) -> int:
    if problem.dimension == 2:
        return 2
    if problem.dimension == 2.5 and problem.z_min == problem.z_max:
        return 2
    return 3


def _constrain_point(problem: TdoaProblem, point: list[float]) -> list[float]:
    if problem.dimension != 2.5 or len(point) < 3:
        return point
    constrained = point[:]
    assert problem.z_min is not None and problem.z_max is not None
    constrained[2] = min(max(constrained[2], problem.z_min), problem.z_max)
    return constrained


def _point3(problem: TdoaProblem, point: list[float]) -> tuple[float, float, float]:
    if len(point) == 3:
        return point[0], point[1], point[2]
    if problem.dimension == 2.5:
        assert problem.z_min is not None
        return point[0], point[1], problem.z_min
    return point[0], point[1], 0.0


def _solve_linear(matrix: list[list[float]], values: list[float]) -> list[float] | None:
    size = len(values)
    augmented = [row[:] + [value] for row, value in zip(matrix, values, strict=True)]

    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) < 1e-12:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]

        divisor = augmented[column][column]
        for index in range(column, size + 1):
            augmented[column][index] /= divisor

        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            for index in range(column, size + 1):
                augmented[row][index] -= factor * augmented[column][index]

    result = [augmented[row][size] for row in range(size)]
    return result if all(math.isfinite(value) for value in result) else None
