# Step 3 design: segments, ARC by value basis, client-level penetration

Status: agreed with the product owner on 2026-12-17. This document is the design; the build follows it.
Synthetic data only. Every number is computed in gold SQL; the AI layer never computes a metric.

## 1. The problem

The first model was built for one client, `demo_foodhub`: one location, two segments named `b2b` and `b2c`, and
customers who always buy in one segment. Real clients break each of those assumptions:

| Real-world case | What broke |
| --- | --- |
| A client has several locations, each with its own operating radius | One radius for the whole client; the market area could not differ per location |
| Segments are named anything and there are 2 to 5 of them (b2b, b2c, b2g, b2b-direct, direct…) | `b2b` / `b2c` were written into about 80 places in SQL, the semantic model and the reports |
| One customer buys in more than one segment, or moves between segments | The segment sat on the customer, not on the sale, so all of a customer's revenue went to their latest segment |
| A unit of business is not always a customer: walk-in sales have no reusable customer ID; a builder's project runs for years and is paid in instalments | ARC was always revenue ÷ customers |
| ARC was calculated in three places (Atlas view, semantic-model measure, revenue per customer) | Three definitions that could drift apart |
| Penetration was measured per location | The question the client asks is about the business as a whole |

## 2. Definitions (the business rules)

**ARC: average revenue per unit, per product, per segment.**
One number per segment × product for the whole client: all locations together, never split by location.
Always the last 12 months (`dim_date.is_last_12_months`).

**Value basis.** Each segment has one value basis, set in the client config at onboarding. It decides the unit:

| value_basis | Use it when | ARC = product revenue ÷ | CD = | Example |
| --- | --- | --- | --- | --- |
| `customer` | each sale is tied to a known, repeat customer (account, invoice, login) | customers who bought the product | customers who bought it ÷ all customers in the segment (customer distribution) | wholesale accounts, online orders with an account |
| `transaction` | sales are not reliably tied to a customer (walk-in, cash, no loyalty card) | transactions that included the product | transactions with it ÷ all transactions in the segment (transaction distribution) | day spa walk-ins, cafés, retail counters |
| `project` | few, large jobs paid in instalments; the customer rarely comes back | projects that included the product | projects with it ÷ all projects in the segment (project distribution) | builders, contractors, installers |

The measure is always called CD; only the unit it counts changes. ARC × CD = the product's revenue per unit in the
segment. Summed over products it is the segment's revenue per unit.

**Penetration** (per zip code and segment) = customers in the zip code ÷ target market in the zip code × 100.
Customers are buyers (a positive line) in the last 12 months (`market.benchmark.penetration_months`, so customers
and revenue cover the same year), placed by their own zip code, in the segment of the sale: a customer who buys in
two segments counts in both. Client level: the zip codes of every location's operating area, each counted once.

**Benchmark levels** (Poor to Remarkable) = percentiles 40 to 90 of penetration over the client's zip codes with
customers, after excluding the unusually high ones (above Q3 + 1.5 × IQR). One set per segment for the whole client.

**Potential** (per zip code, segment, product and level, a year)
= level penetration % × target market × ARC × CD − the product's revenue already earned in that zip code in the last
12 months (never below 0).

**Customer count = ARC's unit** (agreed 2026-12-17). Penetration, the benchmark levels and potential count customers in
the same unit ARC divides by, so customers × ARC always adds back to revenue:

| Value basis | Customers counted | Example: 4 sales from 2 IDs, $35 each |
| --- | --- | --- |
| customer | distinct customers | 2 customers × $70 = $140 |
| transaction | distinct invoices: customers can't be identified, so each sale is one customer | 4 customers × $35 = $140 |
| project | distinct projects (an invoice without a project ID is its own project) | a builder with 3 clients and 4 projects at $550: 4 × $550 = $2,200 |

Counting customer IDs on the transaction basis would halve the example ($70); counting distinct clients on the
project basis would undercount ($1,650) unless projects per client entered the formula, and frequency never does.
On the transaction basis an unidentified regular counts once per visit, so penetration can read high. That comes
from the data (no reusable customer ID), not from the model: reports say so as a data-quality note, and the real
fix is to identify customers in Data Foundation and move the segment to the customer basis. What stays on real
customers: the geography (market area, target market, distance bands, the 85% operating radius).

Level % × target market therefore counts customers in the segment's unit (businesses or households on the customer
basis). How often customers buy (transactions or projects per customer) is extra information for other business
questions and never enters the formula.

**Data history.** The window is always the last 12 months. Silver measures how much history the data covers and every
report states it: "Based on N months of data", with a flag:

| Months of data | Flag | Meaning |
| --- | --- | --- |
| fewer than 12 | red | Not enough data for an annual analysis |
| exactly 12 | green | A full year |
| more than 12 | purple | More than a year (the reports still use the last 12 months; older years give the trend) |

Months = days from the first to the last transaction date ÷ 30.44, rounded.

## 3. The new star schema

```mermaid
erDiagram
    dim_date ||--o{ fact_transaction : "date_key"
    dim_product_services ||--o{ fact_transaction : "product_key"
    dim_customer ||--o{ fact_transaction : "customer_key"
    dim_customer_segment ||--o{ fact_transaction : "segment_key (segment of the sale)"
    dim_client_location ||--o{ fact_transaction : "client_location_key"
    dim_customer_segment ||--o{ dim_customer : "segment_key (latest segment)"
    dim_location ||--o{ dim_customer : "location_key"
    dim_location ||--o{ dim_client_location : "location_key"
    dim_client_location ||--o{ fact_market_area_zip : "client_location_key"
    dim_target_market_attribute ||--o{ fact_target_market_count : "attribute_key"

    fact_transaction {
        varchar transaction_id PK "invoice_number-line_id"
        varchar invoice_id "degenerate"
        varchar project_id "degenerate, NEW"
        int date_key FK
        int customer_key FK
        int product_key FK
        int client_location_key FK
        int segment_key FK "NEW: segment of this sale"
        decimal amount "measure, net"
        int quantity "measure"
    }
    dim_customer_segment {
        int segment_key PK
        varchar segment_name "natural key, from config"
        varchar segment_description
        varchar value_basis "NEW: customer, transaction, project"
    }
    dim_client_location {
        int client_location_key PK
        varchar location_name "natural key"
        varchar location_type
        int location_key FK
        double radius_miles "NEW: confirmed operating radius (file)"
    }
    dim_customer {
        int customer_key PK
        varchar customer_id "natural key"
        varchar customer_name
        int segment_key FK "latest segment, profiles only"
        varchar customer_type
        int location_key FK
    }
    dim_location {
        int location_key PK
        varchar address "natural key"
        varchar zip_code
        varchar city
        varchar state
        double latitude
        double longitude
    }
    dim_date {
        int date_key PK "YYYYMMDD"
        date date
        int analysis_year
        boolean is_last_12_months
    }
    dim_product_services {
        int product_key PK
        varchar category "category only"
    }
    fact_market_area_zip {
        int client_location_key FK
        varchar area_type
        varchar zip_code "joins every market table"
        double distance_miles
    }
    fact_target_market_count {
        varchar zip_code PK
        int attribute_key PK
        int year PK
        int count "measure"
        boolean is_current
    }
    dim_target_market_attribute {
        int attribute_key PK
        varchar segment_name "matches dim_customer_segment"
        varchar attribute_type
        varchar code "NAICS or ACS columns"
    }
```

| Table | Grain | Change |
| --- | --- | --- |
| `fact_transaction` | one row per invoice line (unchanged) | + `segment_key` (segment of the sale), + `project_id` (degenerate) |
| `dim_customer_segment` | one row per segment | built from the config's `segments`, + `value_basis`; a segment found in the data but not in the config gets a row with basis `customer` and a silver warning |
| `dim_client_location` | one row per client location | + `radius_miles`: the analyst's confirmed operating radius |
| `dim_customer` | one row per customer | unchanged; `segment_key` = latest segment, for customer profiles only |
| `dim_date`, `dim_product_services`, `dim_location` | — | unchanged |
| `fact_market_area_zip` | one row per area × zip code | client areas use each location's radius |
| silver `transactions` | one row per invoice line | + `project_id`; `customer_segment` per line from the channel or a data column |

Two roles of the segment: the **sale** (`fact_transaction.segment_key`) drives revenue, ARC, CD, penetration and
potential; the **customer** (`dim_customer.segment_key`) drives customer profiles (personas, new vs repeat). This is
the simple alternative to a Type 2 customer dimension: history is exact where money is counted, with no SCD machinery.

## 4. The operating radius and the market area

```
Customer Atlas, operating radius page        each location: distance bands; the smallest band edge that covers
        │                                    85% of customers (atlas.distance_bands.coverage_target)
        ▼  the analyst decides
config/clients/<client_id>_operating_radius.csv      location_name,radius_miles   (one row per location)
        │
        ▼  gold
dim_client_location.radius_miles  →  fact_market_area_zip: every Census zip code whose centre lies within each
location's radius  →  client market area = those zip codes, each once  →  target market, households, competitors,
partners, zip profiles and the client's customers all join on zip_code
```

- Before the file exists, the suggested radius (the 85% band edge) is used so the pipeline still runs, and reports say
  "Suggested radius, not yet confirmed". Once the file exists: "Confirmed radius".
- The file must name every location in the config, with a positive radius; anything else stops the build with a
  clear message.
- A zip code counts if its centre is inside the radius. A customer outside every radius still counts in revenue and
  ARC, but not in penetration (there is no target market for that zip code).
- Later: nationwide and region-wide clients need an analyst filter on the market area (a list of states, a region, a
  custom zip list). It plugs into the same place (which zip codes make up the client area), so nothing after it changes.

## 5. The calculation layer (gold fact tables and views)

Two gold fact tables hold what every downstream view reads; they are built once, stored as tables and exported
like the star schema. The views below them only read them, so a rule change in either reaches every report without
code changes (the customer-count rule changed one table and 17 views followed).
True star: the shared tables, `dim_target_market_attribute` and every view between them join through surrogate
keys (`segment_key`, `product_key`), never segment or product names; a config segment name is resolved to its
key once, when the dimension rows are built. A test checks each grain is unique and no key is an orphan.

| Table or view | Grain | Rule |
| --- | --- | --- |
| `gold_fact_arc_cd` (table) | segment × product: keys `segment_key` → dim_customer_segment, `product_key` → dim_product_services (+ `All` rows, segment_key 0, on the customer basis for the Atlas) | **the one source of ARC and CD**, by value basis, last 12 months |
| `vw_current_region_arc_cd` | product | Atlas view, now read from `gold_fact_arc_cd` (`All` rows) |
| `vw_revenue_per_customer` | segment | revenue and buyers (in the segment's unit) in the last 12 months; revenue per unit = Σ ARC × CD |
| `vw_operating_radius_setting` | client location | suggested radius (85% band edge), confirmed radius (file), radius used, status |
| `gold_fact_zip_penetration` (table) | zip code × segment, client level: keys `zip_code`, `segment_key` → dim_customer_segment, `client_location_key` → dim_client_location (nearest) | target market, customers in the segment's unit (each once), revenue; the nearest location and its distance band as attributes |
| `vw_penetration_zip`, `vw_benchmark_level` | zip × segment; segment × level | penetration and levels for the whole client |
| `vw_potential_zip` | zip × segment × level | level % × target market × revenue per unit − revenue earned |
| `vw_product_potential_zip`, `vw_product_potential` | zip × segment × product × level; segment × product × level | level % × target market × ARC × CD − product revenue earned |
| `vw_expansion_city_segment` | city × coverage × level × segment | the client benchmark × target market × revenue per customer (full level) |
| `vw_expansion_city`, `vw_expansion_path` | city × coverage × level; city × year | segments summed; year 1 ramps up from the share of the full level the client reaches at home today, to the full level by `expansion.ramp_years` |
| `vw_data_coverage` | client | first and last date, months of data, flag and the report sentence |

## 6. Silver checks

| Check | Action | Rule |
| --- | --- | --- |
| `segment_assigned` | reject | every line has a segment (from its channel or the segment column) |
| `data_history` | warn | months of data; warning below 12 (red flag in the reports) |
| `value_basis_fit` | warn | per segment, suggests the basis: on `customer`, if most customers bought only once, customer IDs may not be reusable → consider `transaction`; on `transaction`, if customers buy two or more times on average → `customer` fits; on `project`, lines without a project ID |

Soft checks never remove data; they inform the analyst, who changes the config if needed.

## 7. How it scales to many clients

**Metadata-driven, not code-driven.** Everything that differs between clients is data in the client's config or the
radius file, loaded into dimensions:

| Varies per client | Where it lives | Read by |
| --- | --- | --- |
| locations | `client_locations` in the config | `dim_client_location` |
| operating radius per location | `<client_id>_operating_radius.csv` | `dim_client_location.radius_miles` |
| segment names, labels, value basis | `segments` in the config | `dim_customer_segment` |
| how a line gets its segment | `silver.customer_segment_by_channel` or `silver.customer_segment_column` | silver |
| project ID column | `silver.project_id_column` | silver → `fact_transaction.project_id` |
| target market per segment | `market.target_market` (NAICS for businesses, ACS income for households) | `dim_target_market_attribute` |
| benchmark levels, expansion goal and cities | `market.benchmark`, `expansion` | views |

The SQL is written once. Onboarding a client = a config file + (after the first run) a radius file. A builder with
`b2g` on the project basis needs no new SQL.

**Isolation.** One database per client (`fcae_client<n>_<name>`), and every silver and gold table carries
`client_name`, ready for a shared Fabric lakehouse later.

**Portability.** Standard SQL views over a star schema; the semantic model (Cube) carries each measure's DAX for the
later Power BI model. Nothing depends on DuckDB-only features in the business logic.

**Cost.** Gold is a full rebuild per client; the heavy joins are at zip-code grain (a few thousand rows per client) and
the 12-month window keeps ARC small. On Fabric, bronze stays incremental and the fact can move to a MERGE by
`transaction_id`.

## 8. What it affects

| Area | Effect |
| --- | --- |
| Star schema | additive: 4 columns; grain unchanged |
| Market tables | the client area uses each location's radius |
| Calculation views | ARC in one place; penetration, benchmark and potential at client level; new product potential and data coverage views |
| Semantic model | the sales view uses the segment of the sale; new cubes for ARC/CD, product potential, data coverage |
| Reports (next pass) | product potential by level; value basis and data flag on the pages; segments from the config everywhere; location filters removed from penetration pages |
| `demo_foodhub` | one location, customer basis for both segments, radius 30 miles: every number stays the same |
| `demo_spa` (parked) | the first real use of the transaction basis (walk-ins) and of several locations |

## 9. Worked example (the test client)

Two locations (Test HQ, radius 20 miles; Test Parma, 10 miles; the areas overlap), three segments, latest date
2025-10-15, window 2024-10-16 to 2025-10-15.

| Segment (basis) | Product | Revenue | Units with it | All units | ARC | CD | ARC × CD |
| --- | --- | --- | --- | --- | --- | --- | --- |
| b2b (customer) | Produce | $500 | 1 customer | 2 | $500 | 50% | $250 |
| b2b (customer) | Bakery | $200 | 2 customers | 2 | $100 | 100% | $100 |
| b2c (transaction) | Produce | $140 | 4 transactions | 4 | $35 | 100% | $35 |
| b2c (transaction) | Bakery | $10 | 1 transaction | 4 | $10 | 25% | $2.50 |
| b2g (project) | Produce | $600 | 1 project | 2 | $600 | 50% | $300 |
| b2g (project) | Bakery | $500 | 1 project | 2 | $500 | 50% | $250 |

- b2b is one number for the client: customer C1 bought at both locations and is counted once.
- On the project basis only instalments billed in the last 12 months count (project P-1's 2024 instalments are older),
  which is the effect of the 12-month rule on long projects.
- Penetration counts the same units: zip 44107 has 3 b2c customers (C3's three invoices, transaction basis) and zip
  44114 has 2 b2g customers (the schools' projects P-1 and P-2, project basis); b2b counts C1 and C2 once each.
- In a zip code with 100 target households and a Remarkable level of 2%, b2c Produce potential =
  2% × 100 × $35 = $70 a year, minus what b2c Produce already earns there.

## 10. Three clients, one model: from client config to numbers

The same SQL runs for every client. Only the config and the radius file differ. Below, three clients with different
segments and value bases go from config, to the dimension rows the config creates, to sample sales and the ARC and
potential that come out. All three are fictional; the numbers are small so they can be checked by hand.

### 10.1 What the config controls

| Config key | Example | Lands in | Effect |
| --- | --- | --- | --- |
| `client_locations` | HQ, a depot | `dim_client_location` | one row per location |
| `<client_id>_operating_radius.csv` | HQ 30 miles | `dim_client_location.radius_miles` | which zip codes form the market area |
| `segments` (name, label, value_basis) | `b2c`, Homeowners, `project` | `dim_customer_segment` | the segments and the unit of ARC and CD |
| `silver.customer_segment_by_channel` | `{b2b: b2b, b2c: b2c}` | silver `customer_segment` | segment from the system a sale came from |
| `silver.customer_segment_column` + `customer_segment_values` | column `sale_type`, `{WALKIN: b2c}` | silver `customer_segment` | segment from a column in the data |
| `silver.project_id_column` | `job_number` | `fact_transaction.project_id` | groups instalment invoices into a project |
| `market.target_market.<segment>` | NAICS 236115 or ACS columns | `dim_target_market_attribute` | who counts as a potential customer |
| `market.benchmark.levels` | Poor 40th … Remarkable 90th | `vw_benchmark_level_setting` | the levels |

### 10.2 Client A: a food hub (today's `demo_foodhub`): two segments, both on the customer basis

```yaml
client_locations:
  - {client_location_id: HQ, location_name: Lakeshore Harvest Warehouse, location_type: HQ, zip_code: "44113", ...}
silver:
  customer_segment_by_channel: {b2b: b2b, b2c: b2c}   # wholesale invoices = b2b, online orders = b2c
segments:
  - {segment: b2b, label: Business customers (wholesale invoicing), value_basis: customer}
  - {segment: b2c, label: Households ordering online,            value_basis: customer}
market:
  target_market:
    b2b: [{type: Grocery stores, naics: "445110"}, {type: Restaurants, naics: "722511"}, ...]
    b2c: [{type: "Households earning $75K+", acs_columns: [B19001_E013, ...]}]
```

`demo_foodhub_operating_radius.csv`:

```
location_name,radius_miles
Lakeshore Harvest Warehouse,30
```

`dim_customer_segment`:

| segment_key | segment_name | segment_description | value_basis |
| --- | --- | --- | --- |
| 1 | b2b | Business customers (wholesale invoicing) | customer |
| 2 | b2c | Households ordering online | customer |

ARC from the real data (`gold_fact_arc_cd`, last 12 months), Produce:

| Segment | Revenue | Customers who bought Produce | All customers | ARC | CD | ARC × CD |
| --- | --- | --- | --- | --- | --- | --- |
| b2b | $22,286 | 20 | 23 | $1,114.30 | 86.96% | $968.95 |
| b2c | $4,316 | 31 | 38 | $139.24 | 81.58% | $113.59 |

Reading it: "A business customer who buys Produce spends $1,114 a year on it, and 87% of business customers buy
it." Summed over the six products, one more business customer is worth $2,573.50 a year and one more household
$220.59 (`vw_revenue_per_customer`).

### 10.3 Client B: a day spa with two branches: walk-ins on the transaction basis

Walk-in clients pay at the counter, mostly without a reusable customer ID, so `b2c` counts transactions. Corporate
wellness contracts are invoiced to companies, so `b2b` counts customers. The segment comes from a column in the till
export.

```yaml
client_locations:
  - {client_location_id: DT, location_name: Downtown spa, location_type: HQ,     zip_code: "44113", ...}
  - {client_location_id: WS, location_name: Westlake spa, location_type: Branch, zip_code: "44145", ...}
silver:
  customer_segment_column: sale_type
  customer_segment_values: {WALKIN: b2c, MEMBER: b2c, CORP: b2b}
segments:
  - {segment: b2c, label: Walk-in and member clients,  value_basis: transaction}
  - {segment: b2b, label: Corporate wellness accounts, value_basis: customer}
market:
  target_market:
    b2c: [{type: "Households earning $75K+", acs_columns: [B19001_E013, ...]}]
    b2b: [{type: Offices of 50+ staff, naics: "541611"}]
```

`demo_spa_operating_radius.csv` (the analyst read 85% reach at 8 and 6 miles):

```
location_name,radius_miles
Downtown spa,8
Westlake spa,6
```

Sample sales (last 12 months):

| invoice | location | customer_id | sale_type → segment | product | revenue |
| --- | --- | --- | --- | --- | --- |
| T-101 | Downtown spa | WALKIN | WALKIN → b2c | Massage | $90 |
| T-102 | Downtown spa | WALKIN | WALKIN → b2c | Facial | $70 |
| T-102 | Downtown spa | WALKIN | WALKIN → b2c | Massage | $90 |
| T-103 | Westlake spa | M-17 | MEMBER → b2c | Massage | $80 |
| I-501 | Downtown spa | ACME | CORP → b2b | Massage | $1,200 |
| I-502 | Westlake spa | ACME | CORP → b2b | Facial | $600 |
| I-503 | Westlake spa | BOLT | CORP → b2b | Massage | $900 |

`gold_fact_arc_cd`:

| Segment (unit) | Product | Revenue | Units with it | All units | ARC | CD | ARC × CD |
| --- | --- | --- | --- | --- | --- | --- | --- |
| b2c (transaction) | Massage | $260 | 3 transactions | 3 | $86.67 | 100% | $86.67 |
| b2c (transaction) | Facial | $70 | 1 transaction | 3 | $70.00 | 33.3% | $23.33 |
| b2b (customer) | Massage | $2,100 | 2 customers | 2 | $1,050.00 | 100% | $1,050.00 |
| b2b (customer) | Facial | $600 | 1 customer | 2 | $600.00 | 50% | $300.00 |

- The b2c unit is the transaction (T-101, T-102, T-103), not the customer: `WALKIN` is not a person, so counting it
  as a customer would make every walk-in one person worth $250. Penetration counts the same unit: 3 b2c customers.
- ACME bought at both branches and is one b2b customer: ARC is for the client, not per location.
- Penetration: the market area is every zip code within 8 miles of Downtown or 6 miles of Westlake, each zip code
  once; one benchmark for b2c and one for b2b.
- Silver soft check: if most b2c lines carried real member IDs and members came back 6 times a year,
  `value_basis_fit` would say "b2c: customers are identifiable and bought 6.0 times a year on average; the customer
  basis fits".

### 10.4 Client C: a home builder: projects paid in instalments

Homeowner renovations and public works are long jobs billed in instalments, so both count projects. The trade
counter sells materials to contractors who walk in, so it counts transactions. Three segments, three names chosen by
the client, two bases.

```yaml
client_locations:
  - {client_location_id: YD, location_name: Main yard, location_type: HQ, zip_code: "44131", ...}
silver:
  customer_segment_column: division
  customer_segment_values: {RESI: b2c, CIVIC: b2g, COUNTER: trade}
  project_id_column: job_number
segments:
  - {segment: b2c,   label: Homeowner renovations, value_basis: project}
  - {segment: b2g,   label: Public works,          value_basis: project}
  - {segment: trade, label: Trade counter,         value_basis: transaction}
market:
  target_market:
    b2c:   [{type: "Owner households earning $100K+", acs_columns: [B19001_E014, ...]}]
    b2g:   [{type: School districts, naics: "611110"}]
    trade: [{type: Residential remodelers, naics: "236118"}]
```

Sample sales (last 12 months; job J-7 started 18 months ago, so its first instalments are outside the window):

| invoice | customer | division → segment | job_number | product | revenue |
| --- | --- | --- | --- | --- | --- |
| B-41 | Patel home | RESI → b2c | J-7 | Kitchen | $12,000 (final instalment) |
| B-55 | Moore home | RESI → b2c | J-9 | Kitchen | $15,000 |
| B-56 | Moore home | RESI → b2c | J-9 | Kitchen | $15,000 |
| B-57 | Moore home | RESI → b2c | J-9 | Bathroom | $8,000 |
| C-12 | City schools | CIVIC → b2g | J-11 | Roofing | $90,000 |
| R-900 | (counter) | COUNTER → trade | | Lumber | $400 |
| R-901 | (counter) | COUNTER → trade | | Lumber | $250 |
| R-901 | (counter) | COUNTER → trade | | Fixings | $50 |

`gold_fact_arc_cd`:

| Segment (unit) | Product | Revenue | Units with it | All units | ARC | CD | ARC × CD |
| --- | --- | --- | --- | --- | --- | --- | --- |
| b2c (project) | Kitchen | $42,000 | 2 projects (J-7, J-9) | 2 | $21,000 | 100% | $21,000 |
| b2c (project) | Bathroom | $8,000 | 1 project (J-9) | 2 | $8,000 | 50% | $4,000 |
| b2g (project) | Roofing | $90,000 | 1 project | 1 | $90,000 | 100% | $90,000 |
| trade (transaction) | Lumber | $650 | 2 transactions | 2 | $325 | 100% | $325 |
| trade (transaction) | Fixings | $50 | 1 transaction | 2 | $50 | 50% | $25 |

- J-9 has three invoices but is one project; its Kitchen revenue ($30,000) is one unit.
- J-7 counts only its final $12,000 instalment, because the window is always the last 12 months. The data-history
  flag tells the reader how much history there is; a builder with 8 months of data gets the red flag ("Not enough
  data for an annual analysis") and the numbers are still shown.
- If some RESI lines had no job number, `value_basis_fit` warns: "b2c: 3 lines have no project ID (each counts its
  invoice as the project)".

Potential in one zip code (illustrative benchmark): 2,000 target households (owner households earning $100K+),
Remarkable level 0.5%, so 10 homeowners at Remarkable.

| Product | Customers at level | × ARC × CD | − earned there | Potential a year |
| --- | --- | --- | --- | --- |
| Kitchen | 10 | × $21,000 | − $12,000 (the Patel home is in this zip code) | $198,000 |
| Bathroom | 10 | × $4,000 | − $0 | $40,000 |

One new homeowner is valued at one project, which is what the project basis means; penetration counts projects too
(the Moore home with J-9 is one customer, a home with two projects in the year would count twice).

### 10.5 What stays the same for every client

- The tables and views: no client has its own SQL.
- ARC and CD: one row per segment × product for the whole client, last 12 months.
- Penetration: customers ÷ target market per zip code, over the zip codes inside any location's radius, each zip
  code once.
- Potential: level % × target market × ARC × CD − revenue earned, per zip code, segment, product and level.

## 11. Open items

- Reports pass: product potential by level, the value basis and data flag on the pages, segments from the config in
  the Superset builders, the public site and the Home story; the Data Foundation product chart to read ARC from
  `gold_fact_arc_cd`.
- Lines without a customer ID (walk-ins, transaction basis): today silver rejects them (`required_fields_present`
  needs `customer_id`) and `fact_transaction` joins `dim_customer` on `customer_id`, so they never reach the counts.
  Needed before `demo_spa` (10.3): keep them, give each a stand-in customer key (e.g. one per invoice), and report it
  as a data-quality limit; customer-based views (new vs repeat, frequency, cross-selling) leave them out.
- Nationwide and region-wide clients: an analyst filter on the market area.
- The radius files are CSV, and the repo ignores `*.csv`: decide whether `config/clients/*_operating_radius.csv` may be
  committed (needed for the GitHub Pages build to show "Confirmed radius").
- Wording still written for b2b/b2c (market share, share scenarios, persona and story text) moves to config-driven
  labels in the reports pass.
