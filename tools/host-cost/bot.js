// 측정 봇 (ADR 0044). 기기 G 의 플레이어 네임스페이스 안에서 돈다. 터널 너머 호스트의 Minecraft 서버에 붙는다.
//
//   node bot.js <서버 주소>[:<포트>] <이름> <모드 파일>
//
// 모드 파일의 한 줄이 지금 모드다. gather 면 스폰 근처에 서 있고, roam 이면 이름으로 정한 방향으로 계속 걷는다.
// 파일을 1초마다 읽는다. 실행 스크립트가 모든 봇의 모드를 한 번에 바꾼다. 끊기면 끝난다(실행 스크립트가 센다).
const fs = require('fs')
const mineflayer = require('mineflayer')

const [address, name, modeFile] = process.argv.slice(2)
const [host, port] = address.split(':')
const bot = mineflayer.createBot({ host, port: Number(port || 25565), username: name, auth: 'offline' })

// 이름 끝의 숫자로 방향을 고른다. 봇마다 다른 방향이라 서로 다른 청크를 읽는다.
const index = Number((name.match(/(\d+)$/) || [0, 0])[1])
const angle = (index * 2 * Math.PI) / 16

let mode = 'gather'
let origin = null

function readMode () {
  try {
    const m = fs.readFileSync(modeFile, 'utf8').trim()
    if (m === 'gather' || m === 'roam') mode = m
  } catch (e) {}
}

bot.once('spawn', () => {
  origin = bot.entity.position.clone()
  console.log(`${Date.now() / 1000} spawn ${name}`)
  setInterval(() => {
    readMode()
    if (mode === 'roam') {
      const target = bot.entity.position.offset(Math.cos(angle) * 10, 0, Math.sin(angle) * 10)
      bot.lookAt(target, true)
      bot.setControlState('forward', true)
      bot.setControlState('sprint', true)
      bot.setControlState('jump', bot.entity.isCollidedHorizontally)
    } else {
      bot.clearControlStates()
    }
  }, 1000)
})

bot.on('kicked', (reason) => { console.log(`${Date.now() / 1000} kicked ${name} ${JSON.stringify(reason)}`); process.exit(3) })
bot.on('error', (err) => { console.log(`${Date.now() / 1000} error ${name} ${err.message}`) })
bot.on('end', () => { console.log(`${Date.now() / 1000} end ${name}`); process.exit(2) })
