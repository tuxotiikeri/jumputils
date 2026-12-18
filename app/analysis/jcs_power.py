"""Theia JCS joint power using normalized moments and native poses."""

import numpy as np


Q_LONG = np.array([[0., -1., 0.], [1., 0., 0.], [0., 0., 1.]])
Q_FOOT = np.array([[0., -1., 0.], [0., 0., -1.], [1., 0., 0.]])
DESCRIPTORS = {
    'L_Hip': ([1, 0, 2], [1, -1, 1]), 'R_Hip': ([1, 0, 2], [1, 1, -1]),
    'L_Knee': ([1, 0, 2], [-1, -1, 1]), 'R_Knee': ([1, 0, 2], [-1, 1, -1]),
    'L_Ankle': ([1, 2, 0], [1, -1, -1]), 'R_Ankle': ([1, 2, 0], [1, 1, 1]),
}


def angular_velocity(rotation, rate):
    out = np.full((len(rotation), 3), np.nan)
    valid = np.isfinite(rotation).all(axis=(1, 2))
    changes = np.diff(np.r_[False, valid, False].astype(int))
    for start, stop in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)):
        if stop - start < 5:
            continue
        r = rotation[start:stop]
        spin = np.gradient(r, 1 / rate, axis=0, edge_order=2) @ r.transpose(0, 2, 1)
        spin = .5 * (spin - spin.transpose(0, 2, 1))
        out[start + 1:stop - 1] = spin[1:-1, [2, 0, 1], [1, 2, 0]]
    return out


def reconstruct_power(key, moment, parent, child, rate):
    """Match the TEKLI research notebooks' oblique JCS reconstruction in W/kg."""
    omega = angular_velocity(child, rate) - angular_velocity(parent, rate)
    e1 = (parent @ Q_LONG)[:, :, 1]
    e3 = (child @ (Q_FOOT if key.endswith('_Ankle') else Q_LONG))[:, :, 2]
    e2 = np.cross(e3, e1)
    with np.errstate(divide='ignore', invalid='ignore'):
        e2 /= np.linalg.norm(e2, axis=1)[:, None]
    basis = np.stack([e2, e1, e3], axis=1)
    order, signs = DESCRIPTORS[key]
    projected = np.empty_like(moment)
    projected[:, order] = moment * signs
    valid = np.flatnonzero(np.isfinite(basis).all(axis=(1, 2)) &
                           np.isfinite(projected).all(axis=1))
    valid = valid[np.linalg.cond(basis[valid]) < 1000]
    vector = np.full_like(moment, np.nan)
    vector[valid] = np.linalg.solve(basis[valid], projected[valid, :, None])[:, :, 0]
    return np.einsum('ni,ni->n', vector, omega)
