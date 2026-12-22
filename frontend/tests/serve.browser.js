import { createServer } from 'vite'

const { TEST_PAGE, TEST_API_PORT, TEST_WEB_PORT, TEST_CACHE } = process.env
if (!TEST_PAGE || !TEST_API_PORT || !TEST_WEB_PORT || !TEST_CACHE) throw Error('需要独立浏览器测试环境')
const server = await createServer({
  cacheDir: TEST_CACHE,
  server: {
    host: '127.0.0.1',
    strictPort: true,
    port: Number(TEST_WEB_PORT),
    proxy: { '/api': { target: 'http://127.0.0.1:' + TEST_API_PORT } },
  },
  plugins: [{
    name: 'login-test',
    configureServer(vite) {
      vite.middlewares.use('/check.html', (_, response) => {
        response.setHeader('Content-Type', 'text/html; charset=utf-8')
        response.end(TEST_PAGE)
      })
    },
  }],
})
await server.listen()
