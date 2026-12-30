// The page only collects numbers and shows the answer. All math happens in bill.ulf: on the server, or in the browser
// for the free version without a server. backend.js is the only file that differs.
import { ask, receipt, NOT_PROVED } from "./backend.js"
const $ = (id) => document.getElementById(id)
const rupees = (paise) => (paise / 100).toLocaleString("en-IN", { style: "currency", currency: "INR" })
const paise = (text) => { const n = Math.round(Number(text) * 100); return text.trim() === "" || !Number.isFinite(n) ? "" : String(n) }
let asked = 0, timer

function addItem(name = "", price = "", count = "1") {
  const row = document.createElement("div")
  row.className = "item"
  const field = (label, value, more) => {
    const input = Object.assign(document.createElement("input"), { value, ...more })
    input.setAttribute("aria-label", label)
    row.append(input)
    return input
  }
  const first = field("Name", name, { placeholder: "Item" })
  field("Price in rupees", price, { type: "number", min: "0", step: "0.01", className: "price" })
  field("Quantity", count, { type: "number", min: "1", max: "1000", step: "1", className: "count" })
  const remove = Object.assign(document.createElement("button"), { type: "button", textContent: "×" })
  remove.setAttribute("aria-label", "Remove this item")
  remove.onclick = () => { row.remove(); later() }
  row.append(remove)
  $("items").append(row)
  return first
}

async function bill() {
  const mine = ++asked
  // a row that is still empty does not count yet
  const items = [...document.querySelectorAll(".item")].filter((r) => r.children[0].value || r.children[1].value || r.children[1].validity.badInput).map((r) => paise(r.querySelector(".price").value) + "x" + r.querySelector(".count").value).join(",")
  let got
  try {
    got = await ask({ items, coupon: paise($("coupon").value || "0"), tax: $("tax").value || "0" })
  } catch {
    got = { error: "The bill could not be calculated. Reload the page to try again." }
  }
  if (mine !== asked) return // a newer question is on its way
  const slip = document.querySelector(".slip")
  slip.classList.toggle("stale", Boolean(got.error))
  $("note").classList.toggle("bad", Boolean(got.error))
  if (got.error) { $("note").textContent = got.error; return }
  $("subtotal").textContent = rupees(got.subtotal)
  $("off").textContent = got.coupon ? "−" + rupees(got.coupon) : rupees(0)
  $("taxed").textContent = rupees(got.tax)
  $("delivery").textContent = got.delivery ? rupees(got.delivery) : "Free"
  $("total").textContent = rupees(got.total)
  $("note").textContent = got.total === 0 ? "The coupon covers everything. The bill never goes below zero." : got.delivery ? "Delivery is free from ₹1,000." : ""
}
const later = () => { clearTimeout(timer); timer = setTimeout(bill, 150) }

const SAYS = {
  line_total: "An item costs exactly price × quantity.",
  add_item: "Adding an item adds exactly its cost.",
  after_coupon: "A coupon never takes the bill below zero.",
  tax_on: "Tax is exact, rounded down to a paisa.",
  delivery_for: "Delivery is ₹40, or free from ₹1,000.",
  to_pay: "The total is exactly the sum of its parts.",
}
async function proof() {
  try {
    const got = await receipt()
    const parts = got.functions.map((f) => ({ ...f, id: f.name.split(": ").pop() })).filter((f) => SAYS[f.id])
    const sure = parts.filter((f) => f.status === "proved").length
    $("summary").textContent = `${sure} of ${parts.length} calculations are proved for every allowed input. ${NOT_PROVED}`
    for (const f of parts) {
      const li = document.createElement("li")
      if (f.status !== "proved") li.className = "open"
      li.append(f.status === "proved" ? SAYS[f.id] : SAYS[f.id] + " (not proved)")
      for (const r of f.rules.filter((r) => r.startsWith("ensures"))) li.append(Object.assign(document.createElement("code"), { textContent: r }))
      $("rules").append(li)
    }
  } catch {
    $("summary").textContent = "The proof receipt could not be read."
  }
}

document.addEventListener("input", later)
$("add").onclick = () => { addItem().focus(); later() }
addItem("Notebook", "120", "3")
addItem("Pen", "25.50", "4")
bill()
proof()
