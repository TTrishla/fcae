// The fact: one row per invoice line. Measures live here; dimensions come through joins.
// meta.dax holds the Power BI equivalent of each measure, for a later move to Power BI.
cube(`fact_transaction`, {
  sql_table: `gold.fact_transaction`,
  title: `Transactions`,
  description: `One row per invoice line. amount is net of discount; refunds are negative.`,

  joins: {
    dim_customer: { relationship: `many_to_one`, sql: `${CUBE}.customer_key = ${dim_customer}.customer_key` },
    dim_product_services: { relationship: `many_to_one`, sql: `${CUBE}.product_key = ${dim_product_services}.product_key` },
    // The segment of each sale (a customer can buy in several); dim_customer -> segment is the customer's latest.
    dim_customer_segment: { relationship: `many_to_one`, sql: `${CUBE}.segment_key = ${dim_customer_segment}.segment_key` },
    dim_date: { relationship: `many_to_one`, sql: `${CUBE}.date_key = ${dim_date}.date_key` },
    dim_client_location: {
      relationship: `many_to_one`,
      sql: `${CUBE}.client_location_key = ${dim_client_location}.client_location_key`,
    },
  },

  measures: {
    revenue: {
      type: `sum`, sql: `amount`, format: `currency`,
      description: `Net revenue (refunds negative).`,
      meta: { dax: `SUM ( fact_transaction[amount] )` },
    },
    quantity: { type: `sum`, sql: `quantity`, meta: { dax: `SUM ( fact_transaction[quantity] )` } },
    lines: { type: `count`, description: `Invoice lines.`, meta: { dax: `COUNTROWS ( fact_transaction )` } },
    invoices: {
      type: `count_distinct`, sql: `invoice_id`,
      meta: { dax: `DISTINCTCOUNT ( fact_transaction[invoice_id] )` },
    },
    buyers: {
      type: `count_distinct`, sql: `customer_key`,
      filters: [{ sql: `${CUBE}.amount > 0` }],
      description: `Unique customers with at least one positive line in the current filter.`,
      meta: { dax: `CALCULATE ( DISTINCTCOUNT ( fact_transaction[customer_key] ), fact_transaction[amount] > 0 )` },
    },
    arc: {
      type: `number`, sql: `${revenue} / NULLIF(${buyers}, 0)`, format: `currency`,
      title: `ARC`,
      description: `Average revenue per customer: revenue / buyers. Not additive: always recalculated, never summed.`,
      meta: { dax: `DIVIDE ( [Revenue], [Buyers] )` },
    },
    all_buyers: {
      multi_stage: true, type: `sum`, sql: `${buyers}`,
      // Like REMOVEFILTERS ( dim_product_services ): drop category from the grouping and the filters.
      grain: { exclude: [dim_product_services.category] },
      filter: { exclude: [dim_product_services.category] },
      description: `Buyers across all product categories (category grouping and filters removed), for CD.`,
      meta: { dax: `CALCULATE ( [Buyers], REMOVEFILTERS ( dim_product_services ) )` },
    },
    cd_pct: {
      multi_stage: true, type: `number`, sql: `100.0 * ${buyers} / NULLIF(${all_buyers}, 0)`,
      title: `CD %`,
      description: `Customer distribution: share of all buyers who bought this category.`,
      meta: { dax: `DIVIDE ( [Buyers], [All Buyers] ) * 100` },
    },
    arc_x_cd: {
      multi_stage: true, type: `number`, sql: `${revenue} / NULLIF(${all_buyers}, 0)`, format: `currency`,
      title: `ARC x CD`,
      description: `Category revenue per customer across the whole base (ARC x CD / 100).`,
      meta: { dax: `DIVIDE ( [Revenue], [All Buyers] )` },
    },
  },

  dimensions: {
    transaction_id: { sql: `transaction_id`, type: `string`, primary_key: true, shown: true },
    invoice_id: { sql: `invoice_id`, type: `string` },
    project_id: { sql: `project_id`, type: `string`, description: `Groups instalment invoices into one project (NULL if none).` },
    client_name: { sql: `client_name`, type: `string` },
  },
});
