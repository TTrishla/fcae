// Customer Atlas, where customers are. Distances and bands are calculated in gold SQL
// (sql/gold/geography_views.sql); the semantic model only counts, sums and divides them.
// meta.dax holds the Power BI equivalent of each measure.

cube(`customer_geography`, {
  sql_table: `gold.vw_customer_geography`,
  title: `Customers by geography`,
  description: `One row per customer, analysis year, client location and geography level (Zip code, City, State). ` +
    `Always filter geography_level to one value.`,
  measures: {
    customers: {
      type: `count_distinct`, sql: `customer_id`,
      description: `Customers who bought in the current filter.`,
      meta: { dax: `DISTINCTCOUNT ( customer_geography[customer_id] )` },
    },
    b2b_customers: {
      type: `count_distinct`, sql: `customer_id`, filters: [{ sql: `${CUBE}.segment_name = 'b2b'` }],
      title: `B2B customers`,
      meta: { dax: `CALCULATE ( DISTINCTCOUNT ( customer_geography[customer_id] ), customer_geography[segment_name] = "b2b" )` },
    },
    b2c_customers: {
      type: `count_distinct`, sql: `customer_id`, filters: [{ sql: `${CUBE}.segment_name = 'b2c'` }],
      title: `B2C customers`,
      meta: { dax: `CALCULATE ( DISTINCTCOUNT ( customer_geography[customer_id] ), customer_geography[segment_name] = "b2c" )` },
    },
    revenue: {
      type: `sum`, sql: `revenue`, format: `currency`,
      meta: { dax: `SUM ( customer_geography[revenue] )` },
    },
    top_order: {
      type: `number`, sql: `${customers} * 1000000000 + ${revenue}`, title: `Top 10 sort key`,
      description: `Sort key for top-N lists: most customers first, ties broken by higher revenue. Not for display.`,
      meta: { dax: `[Customers] * 1000000000 + [Revenue]` },
    },
  },
  dimensions: {
    row_id: {
      sql: `customer_id || '|' || CAST(analysis_year AS VARCHAR) || '|' || client_location || '|' || geography_level`,
      type: `string`, primary_key: true,
    },
    customer_id: { sql: `customer_id`, type: `string` },
    customer_name: { sql: `customer_name`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    client_location: { sql: `client_location`, type: `string` },
    analysis_year: { sql: `analysis_year`, type: `number` },
    analysis_year_label: { sql: `analysis_year_label`, type: `string` },
    geography_level: { sql: `geography_level`, type: `string` },
    geography_level_order: { sql: `geography_level_order`, type: `number` },
    geography_name: { sql: `geography_name`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    city: { sql: `city`, type: `string` },
    state: { sql: `state`, type: `string` },
    latitude: { sql: `latitude`, type: `number` },
    longitude: { sql: `longitude`, type: `number` },
    geocode_level: { sql: `geocode_level`, type: `string` },
  },
});

cube(`distance_band`, {
  sql_table: `gold.vw_customer_distance_band`,
  title: `Customers by distance band`,
  description: `One row per customer, analysis year, client location and every band the customer is inside ` +
    `(distance <= the band's outer edge). in_band marks the one band the customer falls in.`,
  measures: {
    customers_in_band: {
      type: `count_distinct`, sql: `customer_id`, filters: [{ sql: `${CUBE}.in_band` }],
      title: `Customers in band`,
      meta: { dax: `CALCULATE ( DISTINCTCOUNT ( distance_band[customer_id] ), distance_band[in_band] = TRUE () )` },
    },
    customers_inside: {
      type: `count_distinct`, sql: `customer_id`,
      title: `Customers within`,
      description: `Customers at or inside the band's outer edge (running total across bands).`,
      meta: { dax: `DISTINCTCOUNT ( distance_band[customer_id] )` },
    },
    all_customers: {
      multi_stage: true, type: `sum`, sql: `${customers_inside}`,
      // Like REMOVEFILTERS on the band columns: every customer, whatever band is shown.
      grain: { exclude: [band_order, band_label, min_miles, max_miles, band_area_sq_mi, ring_polygon] },
      filter: { exclude: [band_order, band_label, min_miles, max_miles, band_area_sq_mi, ring_polygon] },
      meta: { dax: `CALCULATE ( [Customers within], REMOVEFILTERS ( distance_band[band_order], distance_band[band_label] ) )` },
    },
    band_share_pct: {
      multi_stage: true, type: `number`, sql: `100.0 * ${customers_in_band} / NULLIF(${all_customers}, 0)`,
      title: `Share of customers %`,
      meta: { dax: `DIVIDE ( [Customers in band], [All customers] ) * 100` },
    },
    coverage_pct: {
      multi_stage: true, type: `number`, sql: `100.0 * ${customers_inside} / NULLIF(${all_customers}, 0)`,
      title: `Coverage %`,
      description: `Share of customers within the band's outer edge.`,
      meta: { dax: `DIVIDE ( [Customers within], [All customers] ) * 100` },
    },
    revenue_in_band: {
      // CASE, not a filter: a band with no customers in it shows $0, not an empty value
      type: `sum`, sql: `CASE WHEN ${CUBE}.in_band THEN revenue ELSE 0 END`, format: `currency`,
      title: `Revenue in band`,
      meta: { dax: `CALCULATE ( SUM ( distance_band[revenue] ), distance_band[in_band] = TRUE () )` },
    },
    band_area: {
      type: `max`, sql: `band_area_sq_mi`, title: `Band area (sq mi)`,
      meta: { dax: `MAX ( distance_band[band_area_sq_mi] )` },
    },
    outer_miles: {
      type: `max`, sql: `max_miles`, title: `Outer edge (miles)`,
      meta: { dax: `MAX ( distance_band[max_miles] )` },
    },
    outer_miles_or_last: {
      type: `max`, sql: `COALESCE(max_miles, 1000000)`, title: `Band sort key`,
      description: `Sort key: nearest band first, the open "Over N miles" band last. Not for display.`,
      meta: { dax: `MAX ( distance_band[band_order] )` },
    },
    density: {
      type: `number`, sql: `${customers_in_band} / NULLIF(${band_area}, 0)`,
      title: `Customers per sq mile`,
      meta: { dax: `DIVIDE ( [Customers in band], [Band area (sq mi)] )` },
    },
    density_100: {
      type: `number`, sql: `100.0 * ${customers_in_band} / NULLIF(${band_area}, 0)`,
      title: `Customers per 100 sq miles`,
      description: `Density on a scale people can picture: customers in each 100 square miles of the band.`,
      meta: { dax: `DIVIDE ( 100 * [Customers in band], [Band area (sq mi)] )` },
    },
    revenue_100: {
      type: `number`, sql: `100.0 * ${revenue_in_band} / NULLIF(${band_area}, 0)`, format: `currency`,
      title: `Revenue per 100 sq miles`,
      description: `Revenue for each 100 square miles of the band, so wide and narrow bands compare fairly.`,
      meta: { dax: `DIVIDE ( 100 * [Revenue in band], [Band area (sq mi)] )` },
    },
  },
  dimensions: {
    row_id: {
      sql: `customer_id || '|' || CAST(analysis_year AS VARCHAR) || '|' || client_location || '|' || CAST(band_order AS VARCHAR)`,
      type: `string`, primary_key: true,
    },
    customer_id: { sql: `customer_id`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    client_location: { sql: `client_location`, type: `string` },
    analysis_year: { sql: `analysis_year`, type: `number` },
    analysis_year_label: { sql: `analysis_year_label`, type: `string` },
    band_order: { sql: `band_order`, type: `number` },
    band_label: { sql: `band_label`, type: `string` },
    min_miles: { sql: `min_miles`, type: `number` },
    max_miles: { sql: `max_miles`, type: `number` },
    band_area_sq_mi: { sql: `band_area_sq_mi`, type: `number` },
    client_latitude: { sql: `client_latitude`, type: `number` },
    client_longitude: { sql: `client_longitude`, type: `number` },
    ring_polygon: { sql: `ring_polygon`, type: `string` },
    in_band: { sql: `in_band`, type: `boolean` },
  },
});

cube(`operating_radius`, {
  sql_table: `gold.vw_operating_radius`,
  title: `Operating radius`,
  description: `One row per client location and scope (All customers, each segment, each analysis year). ` +
    `Distances in miles are calculated in gold; filter scope to one value.`,
  measures: {
    customers: { type: `sum`, sql: `customers`, meta: { dax: `SUM ( operating_radius[customers] )` } },
    half_miles: {
      type: `max`, sql: `half_miles`, title: `Half of customers within (miles)`,
      meta: { dax: `MAX ( operating_radius[half_miles] )` },
    },
    reach_miles: {
      type: `max`, sql: `reach_miles`, title: `85% of customers within (miles)`,
      meta: { dax: `MAX ( operating_radius[reach_miles] )` },
    },
    average_miles: {
      type: `max`, sql: `average_miles`, title: `Average distance (miles)`,
      meta: { dax: `MAX ( operating_radius[average_miles] )` },
    },
    furthest_miles: {
      type: `max`, sql: `furthest_miles`, title: `Furthest customer (miles)`,
      meta: { dax: `MAX ( operating_radius[furthest_miles] )` },
    },
    scope_order_max: {
      type: `max`, sql: `scope_order`, title: `Scope sort key`,
      description: `Sort key for rows (segments, then Year 1, 2, 3). Not for display.`,
      meta: { dax: `MAX ( operating_radius[scope_order] )` },
    },
    revenue_inside_half_pct: {
      type: `max`, sql: `revenue_inside_half_pct`, title: `Revenue inside the half-customer radius %`,
      meta: { dax: `MAX ( operating_radius[revenue_inside_half_pct] )` },
    },
  },
  dimensions: {
    row_id: { sql: `client_location || '|' || scope || '|' || scope_value`, type: `string`, primary_key: true },
    client_location: { sql: `client_location`, type: `string` },
    scope: { sql: `scope`, type: `string` },
    scope_value: { sql: `scope_value`, type: `string` },
    scope_order: { sql: `scope_order`, type: `number` },
    furthest_place: { sql: `furthest_place`, type: `string` },
  },
});
