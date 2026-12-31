// Counts page visits and downloads in D1: one number per day and path.
// No cookies, IP addresses or user details are kept. Bots are counted too.
const COUNTED = new Set(['/', '/ulf-0.1.0.tar.gz', '/ulf-website.zip'])

async function count(db, path) {
  const add = db.prepare('INSERT INTO hits (day, path, count) VALUES (date(\'now\'), ?, 1) ' +
    'ON CONFLICT (day, path) DO UPDATE SET count = count + 1').bind(path)
  try {
    await add.run()
  } catch {
    // The first hit after a deploy makes the table.
    await db.prepare('CREATE TABLE IF NOT EXISTS hits (day TEXT, path TEXT, count INTEGER, PRIMARY KEY (day, path))').run()
    await add.run()
  }
}

export default {
  async fetch(request, env, context) {
    const url = new URL(request.url)
    // Copy buttons need HTTPS.
    if (url.hostname === 'www.ulf.life' || (url.hostname === 'ulf.life' && url.protocol === 'http:')) {
      url.hostname = 'ulf.life'
      url.protocol = 'https:'
      return Response.redirect(url, 301)
    }
    const response = await env.ASSETS.fetch(request)
    const { pathname } = url
    if (request.method === 'GET' && response.status === 200 && COUNTED.has(pathname)) {
      context.waitUntil(count(env.DB, pathname).catch(error => console.error(error)))
    }
    return response
  }
}
