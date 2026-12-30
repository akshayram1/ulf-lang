// The version with a server: server.ulf answers.
export const NOT_PROVED = "Network and file work is not proved."
export const ask = async ({ items, coupon, tax }) => (await fetch(`/api/bill?items=${items}&coupon=${coupon}&tax=${tax}`)).json()
export const receipt = async () => (await fetch("/api/proof")).json()
