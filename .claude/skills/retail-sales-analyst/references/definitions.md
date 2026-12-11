# Definitions

All amounts are in pounds sterling (GBP), prices without any cost.

| Term | Definition | Tool field |
|---|---|---|
| Gross sales | Sum of the amounts of product lines on invoices that are not cancellations | `gross_sales` |
| Returns | Sum of the amounts of product lines on cancellations, as a positive figure | `returns` |
| Net sales | Gross sales minus returns. "Sales" alone means this | `net_sales` |
| Return rate | Returns divided by gross sales, in value | `return_rate` |
| Order | One invoice that is not a cancellation and holds at least one product line | `orders` |
| Average order value | Gross sales divided by the number of orders | `average_order_value` |
| Charges | Postage, carriage, fees, discounts, vouchers, manual entries. Never inside sales | `charges_net` |
| Identified customer | A customer number with at least one order in the period | `identified_customers` |
| New customer | A customer whose first order ever falls inside the period | `new_customers` |
| Repeat customer | A customer with two orders or more inside the period | `repeat_customers` |

A cancellation is an invoice whose number starts with C. Its quantities and amounts are
negative in the table.
