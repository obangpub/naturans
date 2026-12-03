"""Parameter sets from the appendix of Gravner and Griffeath (2008), Physica D 237, 385-404.

Each entry is named for the figure it reproduces. For figures that sweep one parameter the
appendix leaves that value out, so we picked values inside the range given in the text.
The kappa values for the Fig. 11 sweep are our own choice.
"""

from dataclasses import dataclass

from naturans.config import EnvironmentChange, GrowthConfig, Kinetics


@dataclass(frozen=True)
class PublishedParameterSet:
    label: str
    morphology: str
    rho: float
    kinetics: Kinetics
    vapor_drift: float = 0.0
    sigma: float = 0.0
    changes: tuple[EnvironmentChange, ...] = ()

    def to_growth_config(
        self, stop_radius: int, max_steps: int, domain_ratio: float = 1.5, seed: int = 0
    ) -> GrowthConfig:
        return GrowthConfig(
            name=self.label,
            rho=self.rho,
            kinetics=self.kinetics,
            domain_radius=round(stop_radius * domain_ratio),
            stop_radius=stop_radius,
            max_steps=max_steps,
            vapor_drift=self.vapor_drift,
            sigma=self.sigma,
            seed=seed,
            changes=self.changes,
        )


def _kinetics(beta, alpha, theta, kappa, mu, gamma) -> Kinetics:
    return Kinetics(beta=beta, alpha=alpha, theta=theta, kappa=kappa, mu=mu, gamma=gamma)


_SIMPLE_STAR = _kinetics(1.75, 0.2, 0.026, 0.15, 0.015, 0.00001)

PUBLISHED_PARAMETER_SETS: tuple[PublishedParameterSet, ...] = (
    PublishedParameterSet(
        "fig02-stellar-dendrite",
        "stellar dendrite",
        0.64,
        _kinetics(1.6, 0.21, 0.0205, 0.07, 0.015, 0.00005),
    ),
    PublishedParameterSet(
        "fig02-sectored-plate",
        "sectored plate, vapor rising",
        0.8,
        _kinetics(2.9, 0.006, 0.004, 0.05, 0.015, 0.0001),
        vapor_drift=0.00002,
    ),
    PublishedParameterSet(
        "fig09-rho-0.40", "plate", 0.40, _kinetics(1.3, 0.08, 0.025, 0.003, 0.07, 0.00005)
    ),
    PublishedParameterSet(
        "fig09-rho-0.45", "sectored plate", 0.45, _kinetics(1.3, 0.08, 0.025, 0.003, 0.07, 0.00005)
    ),
    PublishedParameterSet(
        "fig09-rho-0.50", "dendrite", 0.50, _kinetics(1.3, 0.08, 0.025, 0.003, 0.07, 0.00005)
    ),
    PublishedParameterSet(
        "fig10-beta-1.9", "fern", 0.8, _kinetics(1.9, 0.004, 0.001, 0.05, 0.015, 0.0001)
    ),
    PublishedParameterSet(
        "fig10-beta-2.3", "dendrite", 0.8, _kinetics(2.3, 0.004, 0.001, 0.05, 0.015, 0.0001)
    ),
    PublishedParameterSet(
        "fig10-beta-2.7", "sectored plate", 0.8, _kinetics(2.7, 0.004, 0.001, 0.05, 0.015, 0.0001)
    ),
    PublishedParameterSet(
        "fig11-kappa-0.003",
        "few side branches",
        0.635,
        _kinetics(1.6, 0.4, 0.025, 0.003, 0.015, 0.0005),
    ),
    PublishedParameterSet(
        "fig11-kappa-0.03",
        "more side branches",
        0.635,
        _kinetics(1.6, 0.4, 0.025, 0.03, 0.015, 0.0005),
    ),
    PublishedParameterSet(
        "fig12-mu-0.04",
        "delicate stellar dendrite",
        0.5,
        _kinetics(1.4, 0.1, 0.005, 0.001, 0.04, 0.001),
    ),
    PublishedParameterSet(
        "fig12-mu-0.06", "faceted dendrite", 0.5, _kinetics(1.4, 0.1, 0.005, 0.001, 0.06, 0.001)
    ),
    PublishedParameterSet(
        "fig12-mu-0.08", "stellar plate", 0.5, _kinetics(1.4, 0.1, 0.005, 0.001, 0.08, 0.001)
    ),
    PublishedParameterSet(
        "fig13-simple-star", "simple star", 0.65, _kinetics(1.75, 0.2, 0.026, 0.15, 0.015, 0.0001)
    ),
    PublishedParameterSet(
        "fig13-plate-ends",
        "stellar crystal with plate ends",
        0.36,
        _kinetics(1.09, 0.01, 0.0745, 0.0001, 0.14, 0.00001),
    ),
    PublishedParameterSet(
        "fig13-dendrite-ends",
        "plate with dendrite ends",
        0.38,
        _kinetics(1.06, 0.35, 0.112, 0.001, 0.14, 0.0006),
    ),
    PublishedParameterSet(
        "fig14-ribs", "plate with ribs", 0.37, _kinetics(1.09, 0.02, 0.09, 0.003, 0.12, 0.000001)
    ),
    PublishedParameterSet(
        "fig15a-vapor-rising",
        "sectored plate turning dendritic",
        0.65,
        _kinetics(1.8, 0.6, 0.067, 0.001, 0.05, 0.0005),
        vapor_drift=0.00002,
    ),
    PublishedParameterSet(
        "fig15b-vapor-rising",
        "plate turning dendritic",
        0.35,
        _kinetics(1.4, 0.001, 0.015, 0.05, 0.015, 0.01),
        vapor_drift=0.00005,
    ),
    PublishedParameterSet(
        "fig15c-vapor-falling",
        "dendrite turning faceted",
        0.5,
        _kinetics(1.3, 0.08, 0.025, 0.003, 0.07, 0.00005),
        vapor_drift=-0.00001,
    ),
    PublishedParameterSet(
        "fig15d-vapor-drop",
        "stellar dendrite with broad facets",
        0.66,
        _kinetics(1.6, 0.4, 0.025, 0.075, 0.015, 0.00005),
        changes=(EnvironmentChange(step=4000, vapor_factor=0.6),),
    ),
    PublishedParameterSet(
        "fig15e-vapor-drop",
        "star with curved ridges",
        0.65,
        _SIMPLE_STAR,
        changes=(
            EnvironmentChange(
                step=10000,
                vapor_factor=0.7,
                kinetics=_kinetics(1.75, 0.2, 0.026, 0.01, 0.015, 0.00001),
            ),
        ),
    ),
    PublishedParameterSet(
        "fig15f-vapor-drop",
        "plate with rim",
        0.6,
        _kinetics(1.3, 0.3, 0.1, 0.0001, 0.1, 0.0001),
        changes=(EnvironmentChange(step=7500, vapor_factor=0.6),),
    ),
    PublishedParameterSet(
        "fig16-noisy-dendrite",
        "stellar dendrite with noise",
        0.66,
        _kinetics(1.6, 0.4, 0.025, 0.075, 0.015, 0.00005),
        sigma=0.000006,
    ),
    PublishedParameterSet(
        "fig16-noisy-faceted",
        "faceted dendrite with noise",
        0.65,
        _kinetics(1.6, 0.2, 0.0245, 0.1, 0.015, 0.00005),
        sigma=0.00001,
    ),
    PublishedParameterSet(
        "fig16-noisy-sectored",
        "sectored branching with noise",
        0.8,
        _kinetics(2.6, 0.006, 0.005, 0.05, 0.015, 0.0001),
        sigma=0.00005,
    ),
)
