// What report tools see: one sales view over the star schema
// (like the fields pane of a Power BI semantic model).
view(`sales`, {
  description: `Food hub sales: measures from the fact, attributes from every dimension.`,
  cubes: [
    { join_path: fact_transaction, includes: [`revenue`, `quantity`, `lines`, `invoices`, `buyers`, `arc`,
      `all_buyers`, `cd_pct`, `arc_x_cd`, `invoice_id`, `project_id`] },
    { join_path: fact_transaction.dim_date, prefix: false,
      includes: [`date`, `month`, `quarter`, `year`, `analysis_year`, `analysis_year_label`, `is_last_12_months`, `month_in_year`,
        `month_name`, `month_in_year_date`] },
    { join_path: fact_transaction.dim_product_services, includes: [`category`], prefix: false },
    { join_path: fact_transaction.dim_customer, includes: [`customer_id`, `customer_name`], prefix: false },
    // Segment of each sale, so a customer who buys in two segments counts in both.
    { join_path: fact_transaction.dim_customer_segment, includes: [`segment_name`], prefix: false },
    { join_path: fact_transaction.dim_customer.dim_location, prefix: true,
      includes: [`zip_code`, `city`, `state`, `latitude`, `longitude`, `geocode_level`] },
    { join_path: fact_transaction.dim_client_location, prefix: true,
      includes: [`location_name`, `latitude`, `longitude`] },
    // Same name as in the Atlas cubes, so one dashboard filter covers every chart.
    { join_path: fact_transaction.dim_client_location, prefix: false,
      includes: [{ name: `location_name`, alias: `client_location` }] },
  ],
});
