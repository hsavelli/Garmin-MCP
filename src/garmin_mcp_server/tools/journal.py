"""Things people log by hand: weight, blood pressure, hydration, food and habits."""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from garminconnect import Garmin
from pydantic import Field

from ..client import GarminClient
from ..errors import InvalidRequestError
from ..shaping import compact, pick
from ..toolbox import Day, ItemId, LocalTime, Toolbox

Percent = Annotated[float | None, Field(gt=0, lt=100)]
Grams = Annotated[float | None, Field(ge=0, le=1000)]
MealTime = Annotated[
    str | None,
    Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="Local time as HH:MM. Defaults to now"),
]
Region = Annotated[
    str | None,
    Field(
        pattern=r"^[A-Z]{2}$",
        description="Country of the food database, such as US. Defaults to the user's setting",
    ),
]
Language = Annotated[
    str | None,
    Field(pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$", description="Such as en-US"),
]
MealName = Annotated[
    str,
    Field(
        min_length=1,
        max_length=60,
        description="A meal from the user's nutrition plan, usually breakfast, lunch, dinner or "
        "snacks",
    ),
]


def _raise_if_refused(upload: Any) -> None:
    """Garmin can accept a file and report inside the answer that it did not store it."""
    result = upload.get("detailedImportResult") if isinstance(upload, dict) else None
    failures = result.get("failures") if isinstance(result, dict) else None
    if failures:
        messages = [
            str(message.get("content") or "")
            for failure in failures
            for message in (failure.get("messages") or [])
        ]
        raise InvalidRequestError(
            f"Garmin did not store this: {' '.join(filter(None, messages)) or 'no reason given'}"
        )


async def _meal_id(garmin: GarminClient, day: str, meal: str) -> int:
    """Find a meal by name. Users can rename meals, so Garmin is asked what they are."""
    found = await garmin.call(lambda api: api.get_nutrition_daily_meals(day)) or {}
    meals = {
        str(item["mealName"]).strip().lower(): item["mealId"]
        for item in found.get("meals") or []
        if item.get("mealName") and item.get("mealId")
    }
    wanted = meal.strip().lower()
    if wanted in meals:
        return int(meals[wanted])
    similar = [name for name in meals if name.rstrip("s") == wanted.rstrip("s")]
    if len(similar) == 1:
        return int(meals[similar[0]])
    if not meals:
        raise InvalidRequestError(
            "Garmin returned no meals for this day. Nutrition tracking may not be set up; the "
            "user can do that in the Garmin Connect app."
        )
    raise InvalidRequestError(f"There is no meal {meal!r}. Meals: {', '.join(meals)}")


def register(toolbox: Toolbox) -> None:
    garmin = toolbox.garmin

    @toolbox.read("Nutrition")
    async def get_nutrition(date: Day = "today") -> Any:
        """Return the food log of a day: foods per meal, calories and macros, and goals."""
        day = (await garmin.day(date)).isoformat()
        found = await garmin.call(lambda api: api.get_nutrition_daily_food_log(day))
        return {"date": day, "data": compact(found) or "Nothing logged"}

    @toolbox.read("Search foods")
    async def search_foods(
        query: Annotated[
            str | None, Field(min_length=2, max_length=100, description="Food or brand name")
        ] = None,
        barcode: Annotated[
            str | None, Field(pattern=r"^\d{6,14}$", description="EAN or UPC number")
        ] = None,
        region_code: Region = None,
        language_code: Language = None,
        limit: Annotated[int, Field(ge=1, le=25)] = 10,
    ) -> Any:
        """Search Garmin's food database by name or barcode. Returns the food_id, serving_id
        and source that log_food needs, with calories per serving."""
        if (query is None) == (barcode is None):
            raise InvalidRequestError("Give either a query or a barcode")
        if barcode:
            found: Any = await garmin.call(
                lambda api: api.lookup_food_by_barcode(barcode, region_code, language_code)
            )
        else:
            found = await garmin.call(
                lambda api: api.search_foods(query or "", 0, limit, region_code, language_code)
            )
        return compact(found) or "No foods found"

    @toolbox.read("Habits log")
    async def get_lifestyle_log(
        date: Day = "today",
        list_behaviors: Annotated[
            bool, Field(description="Also list every behavior that can be logged, with its id")
        ] = False,
    ) -> Any:
        """Return the habits logged for a day, such as alcohol, caffeine or meditation."""
        day = (await garmin.day(date)).isoformat()
        calls: dict[str, Callable[[Garmin], Any]] = {
            "log": lambda api: api.get_lifestyle_logging_data(day)
        }
        if list_behaviors:
            calls["behaviors"] = lambda api: [
                pick(item, ("behaviourId", "name", "category", "measurementType", "subTypes"))
                | {"tracked": bool(item.get("tracked"))}
                for item in api.get_lifestyle_behaviors(day) or []
            ]
        return {"date": day, **compact(await garmin.gather(calls))}

    @toolbox.write("Log weight")
    async def log_weight(
        weight: Annotated[float, Field(gt=0, le=1500)],
        unit: Literal["kg", "lbs"] = "kg",
        measured_at: LocalTime = None,
        body_fat_percent: Percent = None,
        body_water_percent: Percent = None,
        muscle_mass_kg: Annotated[float | None, Field(gt=0, le=300)] = None,
        bone_mass_kg: Annotated[float | None, Field(gt=0, le=50)] = None,
        bmi: Annotated[float | None, Field(gt=5, lt=150)] = None,
    ) -> Any:
        """Record a weigh-in, optionally with body composition values from a smart scale."""
        composition = {
            "percent_fat": body_fat_percent,
            "percent_hydration": body_water_percent,
            "muscle_mass": muscle_mass_kg,
            "bone_mass": bone_mass_kg,
            "bmi": bmi,
        }
        given = {name: value for name, value in composition.items() if value is not None}
        if given:
            kilograms = weight if unit == "kg" else weight * 0.45359237
            answer = await garmin.call(
                lambda api: api.add_body_composition(measured_at, round(kilograms, 2), **given),
                write=True,
            )
            _raise_if_refused(answer)
        else:
            await garmin.call(
                lambda api: api.add_weigh_in(weight, unit, measured_at or ""), write=True
            )
        return {"logged": f"{weight:g} {unit}", "measured_at": measured_at or "now"}

    @toolbox.write("Log hydration")
    async def log_hydration(
        amount_ml: Annotated[
            float,
            Field(ge=-10000, le=10000, description="Milliliters. Negative corrects a mistake"),
        ],
        date: Day = "today",
    ) -> Any:
        """Add to the amount of water drunk on a day."""
        if amount_ml == 0:
            raise InvalidRequestError("amount_ml cannot be 0")
        day = None if date == "today" else (await garmin.day(date)).isoformat()
        found = await garmin.call(
            lambda api: api.add_hydration_data(amount_ml, cdate=day), write=True
        )
        return {
            "added_ml": amount_ml,
            "total": compact(found),
        }

    @toolbox.write("Log blood pressure")
    async def log_blood_pressure(
        systolic: Annotated[int, Field(ge=70, le=260)],
        diastolic: Annotated[int, Field(ge=40, le=150)],
        pulse: Annotated[int | None, Field(ge=20, le=250)] = None,
        measured_at: LocalTime = None,
        notes: Annotated[str, Field(max_length=500)] = "",
    ) -> Any:
        """Record a blood pressure reading in mmHg."""
        if systolic <= diastolic:
            raise InvalidRequestError("systolic must be higher than diastolic")
        await garmin.call(
            lambda api: api.set_blood_pressure(
                systolic, diastolic, pulse, timestamp=measured_at or "", notes=notes
            ),
            write=True,
        )
        return {"logged": f"{systolic}/{diastolic}", "measured_at": measured_at or "now"}

    @toolbox.write("Log food")
    async def log_food(
        meal: MealName,
        food_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")],
        serving_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")],
        source: Literal["FATSECRET", "GARMIN"],
        servings: Annotated[float, Field(gt=0, le=1000)] = 1,
        date: Day = "today",
        time: MealTime = None,
        region_code: Region = None,
        language_code: Language = None,
    ) -> Any:
        """Log a food found with search_foods. Use quick_add_food when only the calories are
        known."""
        day = (await garmin.day(date)).isoformat()
        meal_id = await _meal_id(garmin, day, meal)
        await garmin.call(
            lambda api: api.log_food(
                day,
                meal_id,
                food_id,
                serving_id,
                servings,
                source,
                time,
                region_code,
                language_code,
            ),
            write=True,
        )
        return {"logged": food_id, "servings": servings, "meal": meal, "date": day}

    @toolbox.write("Quick add calories")
    async def quick_add_food(
        meal: MealName,
        calories: Annotated[int, Field(ge=0, le=20000)],
        name: Annotated[str | None, Field(min_length=1, max_length=100)] = None,
        carbs_g: Grams = None,
        protein_g: Grams = None,
        fat_g: Grams = None,
        date: Day = "today",
        time: MealTime = None,
    ) -> Any:
        """Log calories and optionally macros without picking a food from the database."""
        day = (await garmin.day(date)).isoformat()
        meal_id = await _meal_id(garmin, day, meal)
        await garmin.call(
            lambda api: api.quick_add_food(
                day, meal_id, calories, name, carbs_g, protein_g, fat_g, meal_time=time
            ),
            write=True,
        )
        return {"logged": name or "Quick add", "calories": calories, "meal": meal, "date": day}

    @toolbox.write("Log habit", repeatable=True)
    async def log_lifestyle_behavior(
        behavior_id: Annotated[
            ItemId, Field(description="The behaviourId from get_lifestyle_log(list_behaviors=true)")
        ],
        date: Day = "today",
        done: Annotated[bool, Field(description="False records that it did not happen")] = True,
        amount: Annotated[
            int | None,
            Field(ge=1, le=25, description="Only for behaviors with measurementType QUANTITY"),
        ] = None,
        sub_type_amounts: Annotated[
            dict[int, Annotated[int, Field(ge=1, le=25)]] | None,
            Field(
                description="Use instead of amount for a behavior with subTypes: an amount for "
                "each sub-type id"
            ),
        ] = None,
    ) -> Any:
        """Log a habit for a day. This replaces what was logged for it that day."""
        day = (await garmin.day(date)).isoformat()
        behaviors = await garmin.call(lambda api: api.get_lifestyle_behaviors(day)) or []
        tracked = any(
            item.get("behaviourId") == behavior_id and item.get("tracked") for item in behaviors
        )
        await garmin.call(
            lambda api: api.log_lifestyle_behavior(
                behavior_id, day, done, amount, sub_type_amounts
            ),
            write=True,
        )
        result = {"behaviourId": behavior_id, "date": day, "done": done}
        if not tracked:
            result["note"] = (
                "The user does not track this behavior, so Garmin will not show the entry. They "
                "can turn it on in the Garmin Connect app."
            )
        return result
