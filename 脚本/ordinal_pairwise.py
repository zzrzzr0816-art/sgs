# -*- coding: utf-8 -*-
"""Ordinal Logistic + Pairwise Ranking 与 Ridge 的交叉验证对比。"""
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import minimize

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / '脚本'))

import 决策引擎.选将评分器 as S  # noqa: E402
from IR监督拟合 import build, TIERS, RANK  # noqa: E402


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30, 30)))


def ordinal_loss_grad(params, X, y, lam):
    d = X.shape[1]
    beta = params[:d]
    theta1 = params[d]
    deltas = params[d + 1:]
    theta = [theta1]
    for delta in deltas:
        theta.append(theta[-1] + np.exp(delta))
    theta = np.array(theta)
    eta = X @ beta
    loss = 0.0
    grad_beta = np.zeros(d)
    grad_theta = np.zeros(len(theta))
    for i in range(len(y)):
        yi = int(y[i]) - 1
        cdf = sigmoid(theta - eta[i])
        if yi == 0:
            prob = cdf[0]
            if prob <= 1e-12:
                return 1e12, np.zeros_like(params)
            loss -= np.log(prob)
            grad_theta[0] += (1.0 / prob) * cdf[0] * (1 - cdf[0])
            grad_beta += (-(1.0 / prob) * (-cdf[0] * (1 - cdf[0]))) * X[i]
        elif yi == len(theta):
            prob = 1 - cdf[-1]
            if prob <= 1e-12:
                return 1e12, np.zeros_like(params)
            loss -= np.log(prob)
            grad_theta[-1] += -(1.0 / prob) * cdf[-1] * (1 - cdf[-1])
            grad_beta += (-(1.0 / prob) * (cdf[-1] * (1 - cdf[-1]))) * X[i]
        else:
            prob = cdf[yi] - cdf[yi - 1]
            if prob <= 1e-12:
                return 1e12, np.zeros_like(params)
            loss -= np.log(prob)
            upper = cdf[yi] * (1 - cdf[yi])
            lower = cdf[yi - 1] * (1 - cdf[yi - 1])
            dprob_deta = -upper + lower
            grad_beta += (-(1.0 / prob) * dprob_deta) * X[i]
            grad_theta[yi] += -(1.0 / prob) * upper
            grad_theta[yi - 1] += (1.0 / prob) * lower
    loss += lam * float(beta @ beta)
    grad_beta += 2 * lam * beta
    grad = np.concatenate([grad_beta, [grad_theta[0]], np.zeros(len(deltas))])
    for j, delta in enumerate(deltas):
        grad[d + 1 + j] = sum(grad_theta[k] for k in range(j + 1, len(theta))) * np.exp(delta)
    return loss, grad


def fit_ordinal(X, y, lam=10.0):
    d = X.shape[1]
    init = np.zeros(d + 1 + 5)
    init[d] = -1.0
    init[d + 1:] = np.log(1.0)
    result = minimize(ordinal_loss_grad, init, args=(X, y, lam), method='L-BFGS-B', jac=True,
                      options={'maxiter': 300, 'ftol': 1e-9})
    return result.x


def predict_ordinal(params, X):
    d = X.shape[1]
    beta = params[:d]
    theta1 = params[d]
    theta = [theta1]
    for delta in params[d + 1:]:
        theta.append(theta[-1] + np.exp(delta))
    theta = np.array(theta)
    eta = X @ beta
    expected = np.ones(len(X))
    for i in range(len(X)):
        cdf = sigmoid(theta - eta[i])
        probs = np.diff(np.concatenate([[0], cdf, [1]]))
        expected[i] = np.sum(np.arange(1, len(theta) + 2) * probs)
    return expected


def pairwise_loss_grad(w, X, y, lam):
    loss = lam * float(w @ w)
    grad = 2 * lam * w
    for i in range(len(y)):
        for j in range(i + 1, len(y)):
            if y[i] == y[j]:
                continue
            sign = 1.0 if y[i] > y[j] else -1.0
            diff = (X[i] - X[j]) * sign
            z = float(diff @ w)
            loss += np.logaddexp(0, -z)
            grad += -sigmoid(-z) * diff
    return loss, grad


def fit_pairwise(X, y, lam=1.0):
    init = np.zeros(X.shape[1])
    result = minimize(pairwise_loss_grad, init, args=(X, y, lam), method='L-BFGS-B', jac=True,
                      options={'maxiter': 300, 'ftol': 1e-9})
    return result.x


def ridge_fit(X, y, alpha=100.0):
    X = np.column_stack([np.ones(len(X)), X])
    reg = np.eye(X.shape[1]) * alpha
    reg[0, 0] = 0
    return np.linalg.solve(X.T @ X + reg, X.T @ y)


def metrics(y_true, score):
    rho = S._spearman(list(zip(score, y_true)))
    return rho


def stratified_folds(y, n_splits=5, seed=0):
    rng = np.random.default_rng(seed)
    folds = [[] for _ in range(n_splits)]
    for cls in np.unique(y):
        idx = np.where(y == cls)[0]
        rng.shuffle(idx)
        for k, value in enumerate(idx):
            folds[k % n_splits].append(int(value))
    return folds


def main():
    anchors = S.load_anchors()
    seen = {}
    for tier in TIERS:
        for gid in anchors['tiers'].get(tier, []):
            seen.setdefault(gid, tier)
    ids, names, X = build()
    label_ids = [gid for gid in ids if gid in seen]
    y = np.array([RANK[seen[gid]] for gid in label_ids], dtype=float)
    X = X[[ids.index(gid) for gid in label_ids]]
    print('n', len(y), 'features', X.shape[1])
    for seed in (0, 1, 2):
        folds = stratified_folds(y, 5, seed)
        scores = {'ordinal': [], 'pairwise': [], 'ridge': []}
        for test in folds:
            train = [i for i in range(len(y)) if i not in set(test)]
            X_train, X_test = X[train], X[test]
            mean, std = X_train.mean(0), X_train.std(0) + 1e-9
            X_train = (X_train - mean) / std
            X_test = (X_test - mean) / std
            y_train, y_test = y[train], y[test]
            params = fit_ordinal(X_train, y_train, 10.0)
            scores['ordinal'].extend(zip(test, predict_ordinal(params, X_test)))
            w = fit_pairwise(X_train, y_train, 1.0)
            scores['pairwise'].extend(zip(test, X_test @ w))
            wr = ridge_fit(X_train, y_train, 100.0)
            scores['ridge'].extend(zip(test, np.column_stack([np.ones(len(X_test)), X_test]) @ wr))
        for method, values in scores.items():
            values.sort(key=lambda item: item[0])
            pred = np.array([value for _, value in values])
            print('seed', seed, method, 'rho', round(metrics(y, pred), 3))


if __name__ == '__main__':
    main()
