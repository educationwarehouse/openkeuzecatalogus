"""Product-specific data-model constants."""

import typing as t

MaterialType = t.Literal["bought", "created", "other"]

PRODUCT_COMPOSITION_LABELS = {
    "package": "Productpakket",
    "single": "Los product",
    "component": "Onderdeel (niet los verkrijgbaar)",
}


DeliveryTypeGroupLabel = t.Literal["Via school", "Particulier"]


class DeliveryTypeLabel(t.TypedDict):
    """Short Dutch label, school-facing explanation and ordering channel of one Edu-V delivery type."""

    name: str
    description: str
    group: DeliveryTypeGroupLabel


# Labels and explanations for the Edu-V `deliveryTypes` codes ("levervarianten"), as agreed with the product owner.
# The codes themselves are defined by Edu-V, see:
# https://edu-v.atlassian.net/wiki/spaces/AFSPRAKENS/pages/137396225/Leveringsorders+aanspraken+leermiddelorders+en+contracten
# `school-admin` is not in our catalogue specs yet (EDUVRFC-107), but is mapped ahead of time.
DELIVERY_TYPE_LABELS: dict[str, DeliveryTypeLabel] = {
    "school-all": {
        "name": "Hele school",
        "description": "Licentie voor alle leerlingen van de school",
        "group": "Via school",
    },
    "school-admin": {
        "name": "School Admin",
        "description": (
            "Functionarissen binnen de onderwijsinstelling, zoals administratief personeel of coördinatoren"
        ),
        "group": "Via school",
    },
    "school-studies": {
        "name": "Per opleiding of leerjaar",
        "description": "Licentie voor alle leerlingen in een opleiding of leerjaar",
        "group": "Via school",
    },
    "school-subjects": {
        "name": "Per vak",
        "description": "Licentie voor alle leerlingen die het vak volgen",
        "group": "Via school",
    },
    "school-groups": {
        "name": "Per klas of groep",
        "description": "Licentie voor een klas of lesgroep",
        "group": "Via school",
    },
    "school-students": {
        "name": "Per leerling (via school)",
        "description": "Licentie per individuele leerling, besteld door de school",
        "group": "Via school",
    },
    "school-employees": {
        "name": "Per medewerker",
        "description": "Licentie voor een docent of andere medewerker",
        "group": "Via school",
    },
    "school-activationcodes": {
        "name": "Activatiecode via school",
        "description": "School verstrekt codes aan leerlingen",
        "group": "Via school",
    },
    "customer-student": {
        "name": "Leerling koopt zelf",
        "description": "Rechtstreeks door leerling of ouder",
        "group": "Particulier",
    },
    "customer-activationcode": {
        "name": "Leerling koopt zelf (activatiecode)",
        "description": "Rechtstreeks door leerling of ouder, met code",
        "group": "Particulier",
    },
}


# Keys follow the Edu-V `priceType` values that come with price tiers.
TIERED_PRICE_TYPE_LABELS = {
    "schoolSize": "Staffelprijzen naar schoolgrootte",
    "tier": "Staffelprijzen per besteld aantal",
}
TIERED_PRICE_QUANTITY_LABELS = {
    "schoolSize": "leerlingen",
    "tier": "exemplaren",
}


class ProductPriceTier(t.TypedDict):
    """One price tier, applicable from `qty` students or ordered copies."""

    qty: int
    price_excl: float | None
    price_incl: float | None


class ProductTieredPricing(t.TypedDict):
    """Price tiers of one product price, keyed by the Edu-V price type."""

    price_type: str
    tiers: list[ProductPriceTier]
