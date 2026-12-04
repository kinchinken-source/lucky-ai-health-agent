import {defineConfig} from '@playwright/test';
export default defineConfig({
  testDir:'./e2e',testMatch:'planning-v21.spec.ts',workers:1,retries:0,timeout:90000,
  outputDir:(process.env.LUCKY_BROWSER_OUTPUT||'../artifacts/planning-v21/browser')+'/playwright',
  reporter:[['list'],['json',{outputFile:(process.env.LUCKY_BROWSER_OUTPUT||'../artifacts/planning-v21/browser')+'/results.json'}]],
  use:{baseURL:'http://127.0.0.1:5189',launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE},screenshot:'only-on-failure'},
  webServer:[
    {command:'../.venv-2/bin/python -m uvicorn backend.planning.demo:app --app-dir .. --host 127.0.0.1 --port 18033 --no-access-log',url:'http://127.0.0.1:18033/api/healthcheck',reuseExistingServer:false,env:{LUCKY_DEMO_DIR:process.env.LUCKY_DEMO_DIR||'/tmp/lucky-v21-browser-isolated'}},
    {command:'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5189 --strictPort',url:'http://127.0.0.1:5189',reuseExistingServer:false,env:{LUCKY_API_TARGET:'http://127.0.0.1:18033'}}
  ]
});
