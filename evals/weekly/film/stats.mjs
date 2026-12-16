// The weekly film's second page, a stat sheet whose numbers count up: PUPPETEER=.../puppeteer-core node stats.mjs RUN_DIR OUT.mp4
// Every number is read from the run's own files; Tesla's are the figures published in 2021 and 2022.
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const [run, out] = process.argv.slice(2), FPS = 30, SECS = 8
const read = f => JSON.parse(readFileSync(join(run, f)))
const design = read('robot/design.json'), timing = read('timing.json'), grade = read('grade/grade.json'), hist = read('history.json').at(-1)
const motors = Object.keys(design.robot.motors), hand = motors.filter(m => /^l_(thumb|index|middle|ring|little)/.test(m)).length
const { series, parallel, capacity_mah } = design.flight.pack
const kg = design.parts.reduce((s, p) => s + p.mass_g, 0) / 1000
const tall = parseFloat(grade.checks.find(c => c.what.endsWith('mm tall')).detail)
const wh = series * 3.6 * parallel * capacity_mah / 1000
// https://en.wikipedia.org/wiki/Optimus_(robot) 173 cm, 57 kg planned (a 2022 prototype was told at 73 kg) | https://www.notateslaapp.com/news/1000/everything-we-know-about-optimus-the-tesla-robot
// 28 motors in the body, 6 a hand, 2.3 kWh | https://www.engadget.com/tesla-debuts-optimus-humanoid-service-robot-ai-day-2022-012054385 45 lb carried
const tesla = [[tall, 1.73], [hand, 6], [motors.length - 2 * hand, 28], [kg, 57], [2 * design.requirements.payload_kg_each_hand, 20.4], [wh / 1000, 2.3]]
const close = tesla.reduce((s, [a, b]) => s + Math.min(a, b) / Math.max(a, b), 0) / tesla.length
const data = {
  number: +hist.version.slice(1), model: hist.model.replace(/^claude-(\w+)-(\d+)-(\d+).*/, '$1 $2.$3'),
  rows: [['Design time', Math.round(timing.minutes), 'time'], ['Tokens', Math.round(timing.tokens.written / 1000), 'k'], ['Parts', design.parts.length, 'n'], ['Motors', motors.length, 'n'],
    ['Tesla Optimus match', Math.round(100 * close), 'pct']],
  small: 'Match: against six published 2021-22 specs.<br>A design on paper, not built yet.',
}
console.log(JSON.stringify(data))

// shortcut: puppeteer-core is borrowed from wherever PUPPETEER points; give the folder a package.json if this ever runs elsewhere
const puppeteer = createRequire(import.meta.url)(process.env.PUPPETEER)
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', args: ['--hide-scrollbars'] })
const page = await browser.newPage()
page.on('pageerror', e => { throw e })
await page.setViewport({ width: 1080, height: 1920 })
await page.goto(pathToFileURL(join(import.meta.dirname, 'stats.html')).href)
const font = readFileSync(join(homedir(), 'Library/Fonts/Outrider-Bold.ttf')).toString('base64')
await page.evaluate(async (font, data) => {
  document.fonts.add(await new FontFace('Outrider', `url(data:font/ttf;base64,${font})`).load())
  build(data)
}, font, data)
const shot = async t => {
  await page.evaluate(t => render(t), t)
  return page.screenshot({ type: 'jpeg', quality: 95 })
}
const ff = spawn('ffmpeg', ['-v', 'error', '-y', '-f', 'image2pipe', '-framerate', FPS, '-c:v', 'mjpeg', '-i', '-', '-c:v', 'libx264', '-crf', '16', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', out], { stdio: ['pipe', 'inherit', 'inherit'] })
for (let i = 0; i < SECS * FPS; i++) if (!ff.stdin.write(await shot(i / FPS))) await once(ff.stdin, 'drain')
ff.stdin.end()
const [code] = await once(ff, 'close')
if (code) process.exitCode = code
await browser.close()
