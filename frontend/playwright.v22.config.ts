import {defineConfig} from '@playwright/test';
const output=process.env.LUCKY_BROWSER_OUTPUT||'../artifacts/planning-v22/browser';
export default defineConfig({
  testDir:'./e2e',testMatch:'planning-v22.spec.ts',workers:1,retries:0,timeout:90000,
  outputDir:output+'/playwright',reporter:[['list'],['json',{outputFile:output+'/results.json'}]],
  use:{baseURL:'http://127.0.0.1:5193',launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE},screenshot:'only-on-failure'},
  webServer:[
    {command:'../.venv-2/bin/python -B -m uvicorn backend.planning.demo:app --app-dir .. --host 127.0.0.1 --port 18053 --no-access-log',url:'http://127.0.0.1:18053/api/healthcheck',reuseExistingServer:false,
      env:{LUCKY_PLANNING_ROLLING_ENABLED:'1',LUCKY_SYNTHETIC_DATE:'2026-11-09',LUCKY_DEMO_DIR:process.env.LUCKY_DEMO_DIR||'/tmp/lucky-v22-browser-isolated'}},
    {command:'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5193 --strictPort',url:'http://127.0.0.1:5193',reuseExistingServer:false,env:{LUCKY_API_TARGET:'http://127.0.0.1:18053'}}
  ]
});
