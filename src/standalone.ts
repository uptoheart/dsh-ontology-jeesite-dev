import { startServer, setDshCtx } from './server.js'

/** 独立启动 JeeSite 开发面板（联调 / 截图用） */
const port = Number(process.env.DSH_JEESITE_PORT ?? 17360)
startServer(port)
  .then(({ url }) => {
    setDshCtx({ dshOntology: { apiVersion: 1 } })
    console.log(`[dsh-ontology-jeesite-dev] standalone server: ${url}`)
  })
  .catch(err => {
    console.error('[dsh-ontology-jeesite-dev] standalone start failed:', err)
    process.exitCode = 1
  })
