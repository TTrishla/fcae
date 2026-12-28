// Industry Analysis and Expansion Blueprint. Every number is calculated in gold SQL
// (sql/gold/market_views.sql); the semantic model only sums, filters and divides those rows.
// meta.dax holds the Power BI equivalent of each measure.

const sum = (table, col, extra = {}) => ({
  type: `sum`, sql: () => col, ...extra,
  meta: { dax: `SUM ( ${table}[${col}] )` },
});
const max = (table, col, extra = {}) => ({
  type: `max`, sql: () => col, ...extra,
  meta: { dax: `MAX ( ${table}[${col}] )` },
});

// ---------- Penetration and benchmark (Industry Analysis, page 4)

cube(`penetration_zip`, {
  sql_table: `gold.vw_penetration_zip_level`,
  title: `Penetration by zip code`,
  description: `One row per zip code of the client's market area (inside any location's radius, each once) and ` +
    `segment. client_location = the zip code's nearest location.`,
  measures: {
    customers: sum(`penetration_zip`, `customers`),
    target_market: sum(`penetration_zip`, `target_market`, { title: `Target market` }),
    revenue_12m: sum(`penetration_zip`, `revenue_12m`, { format: `currency`, title: `Revenue, last 12 months` }),
    zip_codes: {
      type: `count`, title: `Zip codes`,
      meta: { dax: `COUNTROWS ( penetration_zip )` },
    },
    distance_miles_max: max(`penetration_zip`, `distance_miles`, { title: `Miles` }),
    zip_group_order_min: { type: `min`, sql: `zip_group_order`, title: `Group order`, meta: { dax: `MIN ( penetration_zip[zip_group_order] )` } },
    zips_in_area: {
      type: `count_distinct`, sql: `zip_code`, title: `Zip codes in the area`,
      meta: { dax: `DISTINCTCOUNT ( penetration_zip[zip_code] )` },
    },
    zips_with_customers: {
      type: `count_distinct`, sql: `zip_code`, title: `Zip codes with customers`,
      filters: [{ sql: `${CUBE}.customers > 0` }],
      meta: { dax: `CALCULATE ( DISTINCTCOUNT ( penetration_zip[zip_code] ), penetration_zip[customers] > 0 )` },
    },
    penetration_pct: {
      type: `number`, sql: `100.0 * ${CUBE.customers} / NULLIF(${CUBE.target_market}, 0)`, title: `Penetration %`,
      meta: { dax: `DIVIDE ( 100 * [Customers], [Target market] )` },
    },
    one_in: {
      type: `number`, sql: `${CUBE.target_market} / NULLIF(${CUBE.customers}, 0)`, title: `One customer in`,
      description: `Target market per customer: penetration as "1 in N".`,
      meta: { dax: `DIVIDE ( [Target market], [Customers] )` },
    },
  },
  dimensions: {
    row_id: { sql: `zip_code || '|' || segment_name`, type: `string`, primary_key: true },
    client_location: { sql: `client_location`, type: `string`, description: `The zip code's nearest client location.` },
    segment_name: { sql: `segment_name`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    zip_label: { sql: `zip_label`, type: `string` },
    city: { sql: `city`, type: `string` },
    state: { sql: `state`, type: `string` },
    latitude: { sql: `latitude`, type: `number` },
    longitude: { sql: `longitude`, type: `number` },
    distance_miles: { sql: `distance_miles`, type: `number` },
    band_order: { sql: `band_order`, type: `number` },
    band_label: { sql: `band_label`, type: `string` },
    zip_group: { sql: `zip_group`, type: `string` },
    zip_group_label: { sql: `replace(zip_group, ': ', ':' || chr(10))`, type: `string`, description: `Group on two lines.` },
    zip_group_order: { sql: `zip_group_order`, type: `number` },
    level_reached: { sql: `level_reached`, type: `string` },
    zip_penetration_pct: { sql: `penetration_pct`, type: `number`, title: `Zip code penetration %` },
  },
});

cube(`benchmark_level`, {
  sql_table: `gold.vw_benchmark_level`,
  title: `Benchmark levels`,
  description: `Penetration a zip code must reach for each level, per segment for the whole client: percentiles ` +
    `over the zip codes in the benchmark.`,
  measures: {
    penetration_pct: max(`benchmark_level`, `penetration_pct`, { title: `Level penetration %` }),
    level_order_min: { type: `min`, sql: `level_order`, title: `Level order`, meta: { dax: `MIN ( benchmark_level[level_order] )` } },
  },
  dimensions: {
    row_id: { sql: `segment_name || '|' || level`, type: `string`, primary_key: true },
    segment_name: { sql: `segment_name`, type: `string` },
    level: { sql: `level`, type: `string` },
    level_order: { sql: `level_order`, type: `number` },
    level_label: { sql: `level || chr(10) || CAST(CAST(percentile_rank AS INTEGER) AS VARCHAR) || 'th'`, type: `string`,
      description: `Level over its percentile, on two lines (fits under narrow columns).` },
  },
});

cube(`penetration_band`, {
  sql_table: `gold.vw_penetration_band`,
  title: `Penetration by distance band`,
  measures: {
    customers: sum(`penetration_band`, `customers`),
    target_market: sum(`penetration_band`, `target_market`, { title: `Target market` }),
    penetration_pct: {
      type: `number`, sql: `100.0 * ${CUBE.customers} / NULLIF(${CUBE.target_market}, 0)`, title: `Your penetration %`,
      meta: { dax: `DIVIDE ( 100 * [Customers], [Target market] )` },
    },
    average_benchmark_pct: max(`penetration_band`, `average_benchmark_pct`, { title: `Average benchmark %` }),
    band_order_min: { type: `min`, sql: `band_order`, title: `Band order`, meta: { dax: `MIN ( penetration_band[band_order] )` } },
  },
  dimensions: {
    row_id: { sql: `client_location || '|' || segment_name || '|' || band_label`, type: `string`, primary_key: true },
    client_location: { sql: `client_location`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    band_order: { sql: `band_order`, type: `number` },
    band_label: { sql: `band_label`, type: `string` },
  },
});

cube(`potential_zip`, {
  sql_table: `gold.vw_potential_zip`,
  title: `Potential revenue`,
  description: `One row per zip code, segment and benchmark level. Always filter or group by level.`,
  measures: {
    potential: sum(`potential_zip`, `potential`, { format: `currency`, title: `Potential a year` }),
    customers: max(`potential_zip`, `customers`),
    target_market: max(`potential_zip`, `target_market`, { title: `Target market` }),
    zip_penetration_pct: max(`potential_zip`, `penetration_pct`, { title: `Penetration %` }),
    distance_miles: max(`potential_zip`, `distance_miles`, { title: `Miles` }),
    level_order_min: { type: `min`, sql: `level_order`, title: `Level order`, meta: { dax: `MIN ( potential_zip[level_order] )` } },
  },
  dimensions: {
    row_id: { sql: `zip_code || '|' || segment_name || '|' || level`, type: `string`, primary_key: true },
    client_location: { sql: `client_location`, type: `string`, description: `The zip code's nearest client location.` },
    segment_name: { sql: `segment_name`, type: `string` },
    value_basis: { sql: `value_basis`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    zip_label: { sql: `zip_label`, type: `string` },
    zip_group: { sql: `zip_group`, type: `string` },
    level: { sql: `level`, type: `string` },
    level_order: { sql: `level_order`, type: `number` },
  },
});

// ---------- ARC and CD (the one source) and potential by product

cube(`arc_cd`, {
  sql_table: `gold.gold_fact_arc_cd`,
  title: `ARC and CD by segment and product`,
  description: `One row per segment and product category for the whole client, last 12 months. The unit follows ` +
    `the segment's value basis (customer, transaction or project): ARC = revenue / units with the product, CD = ` +
    `units with it / all units in the segment. One row per real segment (the whole-client product view is ` +
    `the Atlas cube, an aggregation worked out from the sales lines). Always filter ` +
    `or group by segment_name.`,
  measures: {
    revenue: sum(`arc_cd`, `revenue`, { format: `currency`, title: `Revenue, last 12 months` }),
    units: sum(`arc_cd`, `units`, { title: `Units with the product` }),
    units_total: max(`arc_cd`, `units_total`, { title: `All units in the segment` }),
    arc: max(`arc_cd`, `arc`, { format: `currency`, title: `ARC` }),
    cd_pct: max(`arc_cd`, `cd_pct`, { title: `CD %` }),
    revenue_per_unit: sum(`arc_cd`, `revenue_per_unit`, { format: `currency`, title: `ARC x CD` }),
  },
  dimensions: {
    row_id: { sql: `segment_name || '|' || category`, type: `string`, primary_key: true },
    segment_name: { sql: `segment_name`, type: `string` },
    segment_description: { sql: `segment_description`, type: `string` },
    value_basis: { sql: `value_basis`, type: `string` },
    unit: { sql: `unit`, type: `string` },
    category: { sql: `category`, type: `string` },
  },
});

cube(`product_potential`, {
  sql_table: `gold.vw_product_potential`,
  title: `Potential by product`,
  description: `One row per segment, product category and benchmark level for the whole client: what reaching ` +
    `the level adds a year (level % x target market x ARC x CD - revenue already earned). Always filter or ` +
    `group by level.`,
  measures: {
    potential: sum(`product_potential`, `potential`, { format: `currency`, title: `Potential a year` }),
    revenue_12m: sum(`product_potential`, `revenue_12m`, { format: `currency`, title: `Revenue, last 12 months` }),
    customers_at_level: sum(`product_potential`, `customers_at_level`, { title: `Customers at the level` }),
    arc: max(`product_potential`, `arc`, { format: `currency`, title: `ARC` }),
    cd_pct: max(`product_potential`, `cd_pct`, { title: `CD %` }),
    revenue_per_unit: max(`product_potential`, `revenue_per_unit`, { format: `currency`, title: `ARC x CD` }),
    level_order_min: { type: `min`, sql: `level_order`, title: `Level order`, meta: { dax: `MIN ( product_potential[level_order] )` } },
  },
  dimensions: {
    row_id: { sql: `segment_name || '|' || category || '|' || level`, type: `string`, primary_key: true },
    segment_name: { sql: `segment_name`, type: `string` },
    value_basis: { sql: `value_basis`, type: `string` },
    unit: { sql: `unit`, type: `string` },
    category: { sql: `category`, type: `string` },
    level: { sql: `level`, type: `string` },
    level_order: { sql: `level_order`, type: `number` },
  },
});

// ---------- Data coverage and operating radius (shown on every report)

cube(`data_coverage`, {
  sql_table: `gold.vw_data_coverage`,
  title: `Data coverage`,
  description: `How much history the data covers: "Based on N months of data" and a flag (red under 12 months, ` +
    `green at 12, purple over 12). The analysis always uses the last 12 months.`,
  measures: {
    months_of_data: max(`data_coverage`, `months_of_data`, { title: `Months of data` }),
  },
  dimensions: {
    client_name: { sql: `client_name`, type: `string`, primary_key: true },
    data_flag: { sql: `data_flag`, type: `string` },
    data_flag_label: { sql: `data_flag_label`, type: `string` },
    data_note: { sql: `data_note`, type: `string` },
    first_date: { sql: `first_date`, type: `time` },
    last_date: { sql: `last_date`, type: `time` },
  },
});

cube(`operating_radius_setting`, {
  sql_table: `gold.vw_operating_radius_setting`,
  title: `Operating radius per location`,
  description: `Suggested radius (covers 85% of the location's customers), the analyst's confirmed radius (the ` +
    `radius file) and the radius used for the market area.`,
  measures: {
    radius_miles: max(`operating_radius_setting`, `radius_miles`, { title: `Radius used (miles)` }),
    suggested_miles: max(`operating_radius_setting`, `suggested_miles`, { title: `Suggested radius (miles)` }),
    confirmed_miles: max(`operating_radius_setting`, `confirmed_miles`, { title: `Confirmed radius (miles)` }),
  },
  dimensions: {
    client_location_key: { sql: `client_location_key`, type: `number`, primary_key: true },
    location_name: { sql: `location_name`, type: `string` },
    radius_status: { sql: `radius_status`, type: `string` },
  },
});

// ---------- Competitors (Industry Analysis, page 1)

cube(`competitor_trend`, {
  sql_table: `gold.vw_competitor_trend`,
  title: `Competitors by year`,
  measures: {
    competitors: sum(`competitor_trend`, `competitors`),
    year_min: { type: `min`, sql: `year`, title: `Year order`, meta: { dax: `MIN ( competitor_trend[year] )` } },
  },
  dimensions: {
    row_id: { sql: `client_location || '|' || year_label`, type: `string`, primary_key: true },
    client_location: { sql: `client_location`, type: `string` },
    year: { sql: `year`, type: `number` },
    year_label: { sql: `year_label`, type: `string` },
    is_latest: { sql: `is_latest`, type: `boolean` },
  },
});

cube(`competitor_change`, {
  sql_table: `gold.vw_competitor_change`,
  title: `Change in competitors`,
  measures: {
    competitors_latest: max(`competitor_change`, `competitors_latest`, { title: `Competitors, latest year` }),
    change_last_year_pct: max(`competitor_change`, `change_last_year_pct`, { title: `Change in the last year %` }),
    change_since_first_pct: max(`competitor_change`, `change_since_first_pct`, { title: `Change since first year %` }),
  },
  dimensions: {
    client_location: { sql: `client_location`, type: `string`, primary_key: true },
  },
});

cube(`competitor_zip`, {
  sql_table: `gold.vw_competitor_zip`,
  title: `Competitors by zip code`,
  measures: {
    competitors: sum(`competitor_zip`, `competitors`),
    customers: sum(`competitor_zip`, `customers`, { title: `Your customers` }),
  },
  dimensions: {
    row_id: { sql: `client_location || '|' || zip_code`, type: `string`, primary_key: true },
    client_location: { sql: `client_location`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    city: { sql: `city`, type: `string` },
    state: { sql: `state`, type: `string` },
    latitude: { sql: `latitude`, type: `number` },
    longitude: { sql: `longitude`, type: `number` },
  },
});

cube(`competitor_type`, {
  sql_table: `gold.vw_competitor_type`,
  title: `Competitors by type (metro area)`,
  measures: {
    businesses: sum(`competitor_type`, `businesses`),
    sales: sum(`competitor_type`, `sales`, { format: `currency`, title: `Sales a year` }),
    employees: sum(`competitor_type`, `employees`),
    sales_per_business: {
      type: `number`, sql: `${CUBE.sales} / NULLIF(${CUBE.businesses}, 0)`, format: `currency`, title: `Average per business`,
      meta: { dax: `DIVIDE ( [Sales a year], [Businesses] )` },
    },
    figure_order_min: { type: `min`, sql: `figure_order`, title: `Order`, meta: { dax: `MIN ( competitor_type[figure_order] )` } },
  },
  dimensions: {
    competitor_type: { sql: `competitor_type`, type: `string`, primary_key: true, shown: true },
    naics: { sql: `naics`, type: `string` },
    is_closest: { sql: `is_closest`, type: `boolean` },
  },
});

// ---------- Industry standard and market share (Industry Analysis, pages 2 and 3)

cube(`industry_standard`, {
  sql_table: `gold.vw_industry_standard`,
  title: `Industry standard`,
  measures: {
    revenue: sum(`industry_standard`, `revenue`, { format: `currency`, title: `Revenue a year` }),
    your_revenue: max(`industry_standard`, `your_revenue`, { format: `currency`, title: `Your revenue` }),
    gap_a_year: sum(`industry_standard`, `gap_a_year`, { format: `currency`, title: `Your gap a year` }),
    gap_over_years: sum(`industry_standard`, `gap_over_years`, { format: `currency`, title: `Gap over 5 years` }),
    standard_order_min: { type: `min`, sql: `standard_order`, title: `Order`, meta: { dax: `MIN ( industry_standard[standard_order] )` } },
  },
  dimensions: {
    standard: { sql: `standard`, type: `string`, primary_key: true, shown: true },
    source: { sql: `source`, type: `string` },
    standard_order: { sql: `standard_order`, type: `number` },
    is_target: { sql: `is_target`, type: `boolean` },
  },
});

cube(`market_share`, {
  sql_table: `gold.vw_market_share`,
  title: `Market share`,
  measures: {
    market_dollars: sum(`market_share`, `market_dollars`, { format: `currency`, title: `Market a year` }),
    your_revenue: sum(`market_share`, `your_revenue`, { format: `currency`, title: `Your sales` }),
    share_pct: {
      type: `number`, sql: `100.0 * ${CUBE.your_revenue} / NULLIF(${CUBE.market_dollars}, 0)`, title: `Your share %`,
      meta: { dax: `DIVIDE ( 100 * [Your sales], [Market a year] )` },
    },
    value_per_tenth_pct: max(`market_share`, `value_per_tenth_pct`, { format: `currency`, title: `Each 0.1% of the market` }),
    one_in: {
      type: `number`, sql: `${CUBE.market_dollars} / NULLIF(${CUBE.your_revenue}, 0)`, title: `Market dollars per your dollar`,
      description: `Your share as "$1 of every $N".`,
      meta: { dax: `DIVIDE ( [Market a year], [Your sales] )` },
    },
    market_order_min: { type: `min`, sql: `market_order`, title: `Order`, meta: { dax: `MIN ( market_share[market_order] )` } },
  },
  dimensions: {
    market: { sql: `market`, type: `string`, primary_key: true, shown: true },
    segment_name: { sql: `segment_name`, type: `string` },
    is_main: { sql: `is_main`, type: `boolean` },
  },
});

cube(`share_scenario`, {
  sql_table: `gold.vw_share_scenario`,
  title: `Market share scenarios`,
  measures: {
    revenue: sum(`share_scenario`, `revenue`, { format: `currency`, title: `Revenue a year` }),
    share_pct: max(`share_scenario`, `share_pct`, { title: `Share %` }),
    scenario_order_min: { type: `min`, sql: `scenario_order`, title: `Order`, meta: { dax: `MIN ( share_scenario[scenario_order] )` } },
  },
  dimensions: {
    scenario: { sql: `scenario`, type: `string`, primary_key: true, shown: true },
  },
});

// ---------- Expansion Blueprint

cube(`expansion_city`, {
  sql_table: `gold.vw_expansion_city`,
  title: `Expansion cities`,
  description: `One row per candidate city, coverage and benchmark level. Filter to one coverage and level ` +
    `(is_comparison, is_recommended, or miles and level).`,
  measures: {
    five_year_revenue: sum(`expansion_city`, `five_year_revenue`, { format: `currency`, title: `5-year total` }),
    year1_revenue: sum(`expansion_city`, `year1_revenue`, { format: `currency`, title: `Year 1` }),
    full_level_revenue: sum(`expansion_city`, `full_level_revenue`, { format: `currency`, title: `A year at the full level` }),
    ramp_start_pct: max(`expansion_city`, `ramp_start_pct`, { title: `Year 1 as % of the full level` }),
    businesses: sum(`expansion_city`, `businesses`),
    households: sum(`expansion_city`, `households`, { title: `Households $75K+` }),
    growth_pct: max(`expansion_city`, `growth_pct`, { title: `Industry growth a year %` }),
    b2b_customers_needed: sum(`expansion_city`, `b2b_customers_needed`, { title: `Businesses needed` }),
    b2c_customers_needed: sum(`expansion_city`, `b2c_customers_needed`, { title: `Households needed` }),
    city_order_min: { type: `min`, sql: `area_order`, title: `City order`, meta: { dax: `MIN ( expansion_city[area_order] )` } },
    level_order_min: { type: `min`, sql: `level_order`, title: `Level order`, meta: { dax: `MIN ( expansion_city[level_order] )` } },
    miles_min: { type: `min`, sql: `miles`, title: `Miles`, meta: { dax: `MIN ( expansion_city[miles] )` } },
  },
  dimensions: {
    row_id: { sql: `city || '|' || coverage || '|' || level`, type: `string`, primary_key: true },
    city: { sql: `city`, type: `string` },
    chosen: { sql: `chosen`, type: `boolean` },
    is_today: { sql: `is_today`, type: `boolean`, title: `Today's area (comparison)` },
    miles: { sql: `miles`, type: `number` },
    coverage: { sql: `coverage`, type: `string` },
    level: { sql: `level`, type: `string` },
    level_order: { sql: `level_order`, type: `number` },
    is_comparison: { sql: `is_comparison`, type: `boolean` },
    is_recommended: { sql: `is_recommended`, type: `boolean` },
  },
});

cube(`expansion_city_segment`, {
  sql_table: `gold.vw_expansion_city_segment`,
  title: `Expansion cities by segment`,
  description: `One row per candidate city, coverage, segment and benchmark level (the client's benchmark and ` +
    `revenue per customer = sum of ARC x CD). Filter to one coverage and level.`,
  measures: {
    year1_revenue: sum(`expansion_city_segment`, `year1_revenue`, { format: `currency`, title: `Year 1` }),
    target_market: sum(`expansion_city_segment`, `target_market`, { title: `Target market` }),
    customers_needed: sum(`expansion_city_segment`, `customers_needed`, { title: `Customers needed` }),
    revenue_per_customer: max(`expansion_city_segment`, `revenue_per_customer`,
      { format: `currency`, title: `Revenue per customer (sum of ARC x CD)` }),
    level_penetration_pct: max(`expansion_city_segment`, `level_penetration_pct`, { title: `Level penetration %` }),
  },
  dimensions: {
    row_id: { sql: `city || '|' || coverage || '|' || segment_name || '|' || level`, type: `string`, primary_key: true },
    city: { sql: `city`, type: `string` },
    chosen: { sql: `chosen`, type: `boolean` },
    is_today: { sql: `is_today`, type: `boolean` },
    miles: { sql: `miles`, type: `number` },
    coverage: { sql: `coverage`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    value_basis: { sql: `value_basis`, type: `string` },
    level: { sql: `level`, type: `string` },
    level_order: { sql: `level_order`, type: `number` },
  },
});

cube(`expansion_path`, {
  sql_table: `gold.vw_expansion_path`,
  title: `Path to the goal`,
  description: `The chosen cities at the recommended coverage and level, year by year.`,
  measures: {
    revenue: sum(`expansion_path`, `revenue`, { format: `currency`, title: `Revenue` }),
    running_total: max(`expansion_path`, `running_total`, { format: `currency`, title: `Running total` }),
    goal_revenue: max(`expansion_path`, `goal_revenue`, { format: `currency`, title: `Goal` }),
    goal_reached_year: max(`expansion_path`, `goal_reached_year`, { title: `Goal reached in year` }),
    ramp_pct: max(`expansion_path`, `ramp_pct`, { title: `% of the full level` }),
    plan_year_min: { type: `min`, sql: `plan_year`, title: `Year order`, meta: { dax: `MIN ( expansion_path[plan_year] )` } },
  },
  dimensions: {
    row_id: { sql: `city || '|' || year_label`, type: `string`, primary_key: true },
    city: { sql: `city`, type: `string` },
    plan_year: { sql: `plan_year`, type: `number` },
    year_label: { sql: `year_label`, type: `string` },
  },
});

// ---------- The takeaway: one plain sentence at the top of each report page

cube(`report_takeaway`, {
  sql_table: `gold.vw_report_takeaway`,
  title: `Report takeaway`,
  description: `One row per report page: the sentence that says what the page means (sql/gold/story_views.sql).`,
  measures: {
    reports: { type: `count`, title: `Reports`, meta: { dax: `COUNTROWS ( report_takeaway )` } },
  },
  dimensions: {
    report_slug: { sql: `report_slug`, type: `string`, primary_key: true, shown: true },
    takeaway: { sql: `takeaway`, type: `string`, title: `Takeaway` },
  },
});
