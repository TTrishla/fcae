// Customer Atlas views from gold. Their classifications are calculated in SQL (gold);
// the semantic model only counts and filters them.

cube(`customer_status`, {
  sql_table: `gold.vw_customer_new_vs_repeat`,
  title: `New vs repeat`,
  measures: {
    customers: { type: `count` },
    revenue: { type: `sum`, sql: `revenue`, format: `currency` },
  },
  dimensions: {
    customer_id: { sql: `customer_id`, type: `string`, primary_key: true, shown: true },
    customer_name: { sql: `customer_name`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    purchase_type: { sql: `purchase_type`, type: `string` },
    customer_status: { sql: `customer_status`, type: `string` },
    first_purchase: { sql: `first_purchase`, type: `time` },
    last_purchase: { sql: `last_purchase`, type: `time` },
  },
});

cube(`purchase_frequency`, {
  sql_table: `gold.vw_customer_purchase_frequency`,
  title: `Purchase frequency`,
  description: `One row per customer and analysis year.`,
  measures: {
    customer_years: { type: `count`, description: `Customer-year rows.` },
    avg_active_months: { type: `avg`, sql: `active_months` },
  },
  dimensions: {
    row_id: { sql: `customer_id || '-' || CAST(analysis_year AS VARCHAR)`, type: `string`, primary_key: true },
    customer_id: { sql: `customer_id`, type: `string` },
    customer_name: { sql: `customer_name`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    client_location: { sql: `client_location`, type: `string` },
    analysis_year: { sql: `analysis_year`, type: `number` },
    analysis_year_label: { sql: `analysis_year_label`, type: `string` },
    purchase_pattern: { sql: `purchase_pattern`, type: `string` },
  },
});

cube(`customer_year`, {
  sql_table: `gold.vw_customer_year_revenue`,
  title: `New vs repeat by year`,
  description: `New = first purchase in that analysis year; Repeat = bought in an earlier year.`,
  measures: {
    revenue: { type: `sum`, sql: `revenue`, format: `currency`, meta: { dax: `SUM ( customer_year[revenue] )` } },
    customers: {
      type: `count_distinct`, sql: `customer_id`,
      meta: { dax: `DISTINCTCOUNT ( customer_year[customer_id] )` },
    },
  },
  dimensions: {
    row_id: {
      sql: `customer_id || '-' || CAST(analysis_year AS VARCHAR) || '-' || client_location`,
      type: `string`, primary_key: true,
    },
    customer_id: { sql: `customer_id`, type: `string` },
    customer_name: { sql: `customer_name`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    client_location: { sql: `client_location`, type: `string` },
    analysis_year: { sql: `analysis_year`, type: `number` },
    analysis_year_label: { sql: `analysis_year_label`, type: `string` },
    customer_type: { sql: `customer_type`, type: `string` },
  },
});

cube(`seasonality`, {
  sql_table: `gold.vw_seasonality`,
  title: `Seasonality`,
  description: `One row per category x segment x month ('All' = total). Filter category and segment to one value each.`,
  measures: {
    avg_monthly_revenue: { type: `max`, sql: `avg_monthly_revenue`, format: `currency` },
    avg_monthly_customers: { type: `max`, sql: `avg_monthly_customers` },
    seasonal_index: { type: `max`, sql: `seasonal_index` },
  },
  dimensions: {
    row_id: { sql: `category || '|' || segment_name || '|' || CAST(month AS VARCHAR)`, type: `string`, primary_key: true },
    category: { sql: `category`, type: `string` },
    segment_name: { sql: `segment_name`, type: `string` },
    month: { sql: `month`, type: `number` },
  },
});
