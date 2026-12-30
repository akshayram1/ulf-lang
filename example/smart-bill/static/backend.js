// The version without a server: bill.ulf runs in the browser as bill.wasm. This file only checks the inputs, like server.ulf does.
import { add_item, after_coupon, tax_on, delivery_for, to_pay } from "./bill.js"

export const NOT_PROVED = "Reading and showing the numbers is not proved."
export const receipt = async () => (await fetch("bill.wasm.proof.json")).json()

const number = (text, most) => /^[0-9]{1,9}$/.test(text) && Number(text) <= most ? Number(text) : -1
const problem = (error) => ({ error })

export async function ask({ items, coupon: off, tax: rate }) {
  const coupon = number(off, 100000000), percent = number(rate, 100), rows = items.split(",")
  if (coupon < 0) return problem("The coupon must be from 0 to 10,00,000 rupees.")
  if (percent < 0) return problem("The tax must be a whole number from 0 to 100.")
  if (rows.length > 50) return problem("At most 50 items.")
  let subtotal = 0n
  for (const row of rows) {
    const pair = row.split("x")
    if (pair.length !== 2) return problem("Add at least one item, with a price and a quantity.")
    const price = number(pair[0], 100000000), count = number(pair[1], 1000)
    if (price < 0 || count < 1) return problem("Every item needs a price up to 10,00,000 rupees and a quantity from 1 to 1000.")
    subtotal = add_item(subtotal, price, count)
    if (subtotal > 5000000000000n) return problem("This bill is too big.")
  }
  const amount = after_coupon(subtotal, coupon), tax = tax_on(amount, percent), delivery = delivery_for(amount)
  const got = { subtotal, coupon: subtotal - amount, tax, delivery, total: to_pay(amount, tax, delivery) }
  return Object.fromEntries(Object.entries(got).map(([k, v]) => [k, Number(v)])) // all are far below what a number can hold
}
