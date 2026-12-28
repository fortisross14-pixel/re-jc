"""The places this page covers. Edit here to add or drop areas."""

# 07311 (Harborside) is left out: Realtor.com publishes nothing for it.
ZIPS = {
    "07302": "JC Downtown",
    "07310": "JC Newport",
    "07306": "JC Journal Square",
    "07307": "JC Heights",
    "07304": "JC Bergen-Lafayette",
    "07305": "JC Greenville",
    "07030": "Hoboken",
    "07086": "Weehawken",
    "07087": "Union City",
    "07093": "West New York",
    "07047": "North Bergen",
    "07094": "Secaucus",
    "07002": "Bayonne",
    "07032": "Kearny",
    "07029": "Harrison",
}

JERSEY_CITY = ["07302", "07310", "07306", "07307", "07304", "07305"]

COUNTY_FIPS = "34017"
METRO_CBSA = "35620"

# Zillow neighborhoods are taken for these cities.
NEIGHBORHOOD_CITIES = ["Jersey City", "Hoboken"]

# Cities whose homes for sale are fetched when a RentCast key is set. Each costs
# one call per 500 listings, out of 50 free calls a month, on every refresh.
LISTING_CITIES = ["Jersey City", "Hoboken", "Weehawken"]
