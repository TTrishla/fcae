cube(`dim_date`, {
  sql_table: `gold.dim_date`,
  title: `Date`,
  dimensions: {
    date_key: { sql: `date_key`, type: `number`, primary_key: true },
    date: { sql: `date`, type: `time` },
    month: { sql: `month`, type: `number` },
    quarter: { sql: `quarter`, type: `number` },
    year: { sql: `year`, type: `number` },
    day_of_week: { sql: `day_of_week`, type: `string` },
    analysis_year: {
      sql: `analysis_year`, type: `number`,
      description: `12-month period ending on the latest date; the highest number is the latest year.`,
    },
    analysis_year_label: { sql: `analysis_year_label`, type: `string`, description: `Year 1, Year 2, ...` },
    is_last_12_months: { sql: `is_last_12_months`, type: `boolean`, description: `The latest analysis year.` },
    month_in_year: {
      sql: `month_in_year`, type: `number`,
      description: `Order of the calendar month within an analysis year (1 = month after the latest month).`,
    },
    month_name: { sql: `month_name`, type: `string` },
    month_in_year_date: {
      sql: `month_in_year_date`, type: `time`,
      description: `The month in a fixed reference year: one shared month axis for every analysis year.`,
    },
  },
});

cube(`dim_product_services`, {
  sql_table: `gold.dim_product_services`,
  title: `Product`,
  description: `Category level only (no sub-category until confirmed).`,
  dimensions: {
    product_key: { sql: `product_key`, type: `number`, primary_key: true },
    category: { sql: `category`, type: `string` },
  },
});

cube(`dim_customer`, {
  sql_table: `gold.dim_customer`,
  title: `Customer`,
  joins: {
    dim_customer_segment: {
      relationship: `many_to_one`, sql: `${CUBE}.segment_key = ${dim_customer_segment}.segment_key`,
    },
    dim_location: { relationship: `many_to_one`, sql: `${CUBE}.location_key = ${dim_location}.location_key` },
  },
  measures: {
    customers: { type: `count`, description: `Customers in the customer table.` },
  },
  dimensions: {
    customer_key: { sql: `customer_key`, type: `number`, primary_key: true },
    customer_id: { sql: `customer_id`, type: `string` },
    customer_name: { sql: `customer_name`, type: `string` },
  },
});

cube(`dim_customer_segment`, {
  sql_table: `gold.dim_customer_segment`,
  title: `Segment`,
  dimensions: {
    segment_key: { sql: `segment_key`, type: `number`, primary_key: true },
    segment_name: { sql: `segment_name`, type: `string` },
    segment_description: { sql: `segment_description`, type: `string` },
    value_basis: {
      sql: `value_basis`, type: `string`,
      description: `The unit of ARC and CD for the segment: customer, transaction or project.`,
    },
  },
});

// Customer locations. The client's own locations are a separate cube (below), so the
// model has one unambiguous path from the fact to each place (a role-playing dimension).
cube(`dim_location`, {
  sql_table: `gold.dim_location`,
  title: `Customer location`,
  dimensions: {
    location_key: { sql: `location_key`, type: `number`, primary_key: true },
    address: { sql: `address`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    city: { sql: `city`, type: `string` },
    state: { sql: `state`, type: `string` },
    region: { sql: `region`, type: `string` },
    latitude: { sql: `latitude`, type: `number` },
    longitude: { sql: `longitude`, type: `number` },
    geocode_level: { sql: `geocode_level`, type: `string` },
  },
});

cube(`dim_client_location`, {
  sql: `SELECT c.client_location_key, c.location_name, c.location_type, c.radius_miles,
               l.address, l.zip_code, l.city, l.state, l.latitude, l.longitude
        FROM gold.dim_client_location c
        JOIN gold.dim_location l ON l.location_key = c.location_key`,
  title: `Client location`,
  dimensions: {
    client_location_key: { sql: `client_location_key`, type: `number`, primary_key: true },
    location_name: { sql: `location_name`, type: `string` },
    location_type: { sql: `location_type`, type: `string` },
    radius_miles: { sql: `radius_miles`, type: `number`, description: `The analyst's confirmed operating radius (empty until the radius file sets it).` },
    address: { sql: `address`, type: `string` },
    zip_code: { sql: `zip_code`, type: `string` },
    latitude: { sql: `latitude`, type: `number` },
    longitude: { sql: `longitude`, type: `number` },
  },
});
