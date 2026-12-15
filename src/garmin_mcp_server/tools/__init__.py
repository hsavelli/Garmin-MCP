"""The tools, grouped by area. Each module has one ``register`` function."""

from ..toolbox import Toolbox
from . import account, activities, deletion, health, journal, training, workouts


def register_all(toolbox: Toolbox) -> None:
    for module in (account, health, training, activities, workouts, journal, deletion):
        module.register(toolbox)
