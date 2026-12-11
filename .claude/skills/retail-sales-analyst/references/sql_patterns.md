# SQL patterns for `run_select`

DuckDB SQL. Tables: `sales_lines`, `products`, `dates`. Always filter `kind = 'product'` for
sales. There is no customer column here.

**Net sales of one product by month** (find the code with `find_product` first)

```sql
SELECT strftime(invoice_date, '%Y-%m') AS month, round(sum(amount), 2) AS net_sales
FROM sales_lines WHERE kind = 'product' AND stock_code = '22423'
GROUP BY 1 ORDER BY 1
```

**Lines per order** (how many different articles an order holds)

```sql
SELECT round(avg(n), 1) AS lines_per_order
FROM (SELECT invoice, count(*) AS n FROM sales_lines
      WHERE kind = 'product' AND NOT is_return AND invoice_date BETWEEN '2011-01-01' AND '2011-12-09'
      GROUP BY 1)
```

**Orders by hour of the day**

```sql
SELECT hour(invoice_ts) AS hour, count(DISTINCT invoice) AS orders
FROM sales_lines WHERE kind = 'product' AND NOT is_return
GROUP BY 1 ORDER BY 1
```

**Products first sold in a period**

```sql
SELECT count(*) AS new_products FROM products
WHERE kind = 'product' AND first_sold BETWEEN '2011-01-01' AND '2011-12-09'
```

**Charges by type**

```sql
SELECT p.description, round(sum(s.amount), 2) AS amount
FROM sales_lines s JOIN products p USING (stock_code)
WHERE s.kind = 'charge' GROUP BY 1 ORDER BY 2 DESC LIMIT 10
```
