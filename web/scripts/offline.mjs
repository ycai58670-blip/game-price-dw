import fs from 'node:fs'
const read = (file) => fs.readFileSync('dist-demo/' + file, 'utf8')
const feeds = {}
for (const file of fs.readdirSync('dist-demo/feeds', { recursive: true }))
  if (file.endsWith('.json'))
    feeds[file.replaceAll('\\', '/').slice(0, -5)] = JSON.parse(
      read('feeds/' + file),
    )
const images = Object.fromEntries(
  fs
    .readdirSync('examples')
    .map((file) => [
      'images/' + file,
      'data:image/jpeg;base64,' +
        fs.readFileSync('examples/' + file).toString('base64'),
    ]),
)
const html = read('index.html')
  .replace(
    /<link rel="stylesheet"[^>]*href="([^"]+)"[^>]*>/,
    (_, src) => '<style>' + read(src) + '</style>',
  )
  .replace(
    /<script type="module"[^>]*src="([^"]+)"[^>]*><\/script>/,
    (_, src) =>
      '<script>window.__OFFLINE__=' +
      JSON.stringify({ feeds, images }).replaceAll('<', '\\u003c') +
      '</script><script type="module">' +
      read(src).replaceAll('</script', '<\\/script') +
      '</script>',
  )
fs.writeFileSync('DealScope_Final_preview.html', html)
