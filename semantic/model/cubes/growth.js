// Personas, cross-selling and partners. Every number is calculated in gold SQL (sql/gold/atlas_views.sql,
// sql/gold/market_views.sql); the semantic model only sums, filters and divides those rows.
// meta.dax holds the Power BI equivalent of each measure.

const sum = (table, col, extra = {}) => ({
  type: `sum`, sql: () => col, ...extra,
  meta: { dax: `SUM ( ${table}[${col}] )` },
});
const max = (table, col, extra = {}) => ({
  type: `max`, sql: () => col, ...extra,
  meta: { dax: `MAX ( ${table}[${col}] )` },
});
const min = (table, col, extra = {}) => ({
  type: `min`, sql: () => col, ...extra,
  meta: { dax: `MIN ( ${table}[${col}] )` },
});

// ---------- Personas (Customer Atlas: your ideal customers)

cube(`persona`, {
  sql_table: `gold.vw_persona`,
  title: `Personas`,
  description: `One row per segment: the ideal customers, how they buy and who they are.`,
  measures: {
    customers: sum(`persona`, `customers`),
    ideal_customers: sum(`persona`, `ideal_customers`, { title: `Ideal customers` }),
    ideal_revenue_share_pct: max(`persona`, `ideal_revenue_share_pct`, { title: `Share of the segment's revenue %` }),
    ideal_revenue_per_customer_12m: max(`persona`, `ideal_revenue_per_customer_12m`,
      { format: `currency`, title: `Revenue a year per ideal customer` }),
    revenue_per_customer_12m: max(`persona`, `revenue_per_customer_12m`,
      { format: `currency`, title: `Revenue a year per customer` }),
  },
  dimensions: {
    segment_name: { sql: `segment_name`, type: `string`, primary_key: true, public: true },
    persona_text: { sql: `persona_text`, type: `string`, title: `Persona` },
    ideal_customer_types: { sql: `ideal_customer_types`, type: `string` },
  },
});

cube(`persona_story`, {
  sql_table: `gold.vw_persona_story`,
  title: `Persona profile`,
  description: `The persona in words: one row per segment and section ('All' = the introduction).`,
  measures: {
    section_order_min: min(`persona_story`, `section_order`, { title: `Section order` }),
  },
  dimensions: {
    row_id: { sql: `segment_name || '|' || CAST(section_order AS VARCHAR)`, type: `string`, primary_key: true },
    segment_name: { sql: `segment_name`, type: `string` },
    persona_name: { sql: `persona_name`, type: `string` },
    heading: { sql: `heading`, type: `string` },
    body: { sql: `body`, type: `string` },
  },
});

cube(`ideal_customer`, {
  sql_table: `gold.vw_ideal_customer`,
  title: `Ideal customers`,
  description: `Every customer with the ideal-customer flag (config personas.ideal_customer).`,
  measures: {
    customers: {
      type: `count_distinct`, sql: `customer_id`, title: `Customers`,
      meta: { dax: `DISTINCTCOUNT ( ideal_customer[customer_id] )` },
    },
    revenue_3y: sum(`ideal_customer`, `revenue_3y`, { format: `currency`, title: `Revenue, 3 years` }),
    revenue_12m: sum(`ideal_customer`, `revenue_12m`, { format: `currency`, title: `Revenue, last 12 months` }),
    distance_miles: max(`ideal_customer`, `distance_miles`, { title: `Miles` }),
  },
  dimensions: {
    customer_id: { sql: `customer_id`, type: `string`, primary_key: true },
    customer_name: { sql: `customer_name`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    customer_type: { sql: `customer_type`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    purchase_type: { sql: `purchase_type`, type: `string` },
    customer_status: { sql: `customer_status`, type: `string` },
    purchase_pattern: { sql: `purchase_pattern`, type: `string` },
    top_category: { sql: `top_category`, type: `string` },
    is_ideal: { sql: `is_ideal`, type: `boolean` },
  },
});

// ---------- Cross-selling (Customer Atlas: sell more)

cube(`cross_selling`, {
  sql_table: `gold.vw_cross_selling`,
  title: `Cross-selling`,
  description: `One row per product pair and segment ('All' = both), last 3 years.`,
  measures: {
    customers_a: sum(`cross_selling`, `customers_a`, { title: `Buy the first product` }),
    customers_both: sum(`cross_selling`, `customers_both`, { title: `Buy both` }),
    customers_a_not_b: sum(`cross_selling`, `customers_a_not_b`, { title: `Buy the first, not the second` }),
    attach_rate_pct: {
      type: `number`, sql: `100.0 * ${CUBE.customers_both} / NULLIF(${CUBE.customers_a}, 0)`,
      title: `Also buy the second %`,
      meta: { dax: `DIVIDE ( 100 * [Buy both], [Buy the first product] )` },
    },
  },
  dimensions: {
    row_id: { sql: `segment_name || '|' || product_a || '|' || product_b`, type: `string`, primary_key: true },
    segment_name: { sql: `segment_name`, type: `string` },
    product_a: { sql: `product_a`, type: `string`, title: `They buy` },
    product_b: { sql: `product_b`, type: `string`, title: `Offer them` },
    pair_label: { sql: `product_a || chr(10) || '→ ' || product_b`, type: `string`,
      description: `"They buy" over "offer them", on two lines.` },
  },
});

cube(`cross_selling_customer`, {
  sql_table: `gold.vw_cross_selling_customer`,
  title: `Cross-selling customers`,
  description: `Each customer and a product they do not buy yet, with the referral tag.`,
  measures: {
    customers: {
      type: `count_distinct`, sql: `customer_id`, title: `Customers`,
      meta: { dax: `DISTINCTCOUNT ( cross_selling_customer[customer_id] )` },
    },
    offers: {
      type: `count`, title: `Offers`,
      meta: { dax: `COUNTROWS ( cross_selling_customer )` },
    },
    attach_rate_pct: max(`cross_selling_customer`, `attach_rate_pct`, { title: `Bought together by %` }),
  },
  dimensions: {
    row_id: { sql: `customer_id || '|' || product_to_offer`, type: `string`, primary_key: true },
    customer_name: { sql: `customer_name`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    customer_type: { sql: `customer_type`, type: `string` },
    customer_status: { sql: `customer_status`, type: `string` },
    referral_tag: { sql: `referral_tag`, type: `string` },
    last_12_months: { sql: `last_12_months`, type: `string`, title: `Last 12 months`, description: `The referral tag in plain words.` },
    product_to_offer: { sql: `product_to_offer`, type: `string` },
    because_they_buy: { sql: `because_they_buy`, type: `string` },
  },
});

// ---------- Partners (Expansion Blueprint: partners)

cube(`partner_zip`, {
  sql_table: `gold.vw_partner_zip`,
  title: `Partner candidates by zip code`,
  description: `Strategic and acquisition partner candidates per zip code inside the radius, ranked.`,
  measures: {
    businesses: sum(`partner_zip`, `businesses`, { title: `Candidates` }),
    zip_codes: {
      type: `count_distinct`, sql: `zip_code`, title: `Zip codes`,
      meta: { dax: `DISTINCTCOUNT ( partner_zip[zip_code] )` },
    },
    potential_at_top_level: max(`partner_zip`, `potential_at_top_level`,
      { format: `currency`, title: `Untapped revenue a year in the zip code` }),
    customers: max(`partner_zip`, `customers`, { title: `Your customers there` }),
    priority_rank_min: min(`partner_zip`, `priority_rank`, { title: `Priority` }),
  },
  dimensions: {
    row_id: { sql: `client_location || '|' || partner_kind || '|' || zip_code`, type: `string`, primary_key: true },
    client_location: { sql: `client_location`, type: `string` },
    partner_kind: { sql: `partner_kind`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    zip_label: { sql: `zip_label`, type: `string` },
    city: { sql: `city`, type: `string` },
    state: { sql: `state`, type: `string` },
    latitude: { sql: `latitude`, type: `number` },
    longitude: { sql: `longitude`, type: `number` },
    types: { sql: `types`, type: `string`, title: `Types (candidates)` },
    priority_rank: { sql: `priority_rank`, type: `number` },
  },
});

cube(`partner_type`, {
  sql_table: `gold.vw_partner_type`,
  title: `Partner candidates by type`,
  description: `Partner candidates by type inside the radius.`,
  measures: {
    businesses: sum(`partner_type`, `businesses`, { title: `Candidates` }),
    zip_codes: sum(`partner_type`, `zip_codes`, { title: `Zip codes` }),
    businesses_in_top_10_zips: sum(`partner_type`, `businesses_in_top_10_zips`,
      { title: `In your 10 priority zip codes` }),
  },
  dimensions: {
    row_id: { sql: `partner_kind || '|' || naics`, type: `string`, primary_key: true },
    partner_kind: { sql: `partner_kind`, type: `string` },
    naics: { sql: `naics`, type: `string` },
    official_name: { sql: `official_name || ' (' || naics || ')'`, type: `string`, title: `Official name (NAICS code)` },
  },
});
