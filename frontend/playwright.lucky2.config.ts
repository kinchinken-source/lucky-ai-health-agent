import {defineConfig} from '@playwright/test';
export default defineConfig({
  testDir:'./e2e',testMatch:'lucky2.spec.ts',workers:1,retries:0,timeout:90000,
  outputDir:(process.env.LUCKY_BROWSER_OUTPUT||'../artifacts/lucky2/browser')+'/playwright',
  reporter:[['list'],['json',{outputFile:(process.env.LUCKY_BROWSER_OUTPUT||'../artifacts/lucky2/browser')+'/results.json'}]],
  use:{baseURL:'http://127.0.0.1:5179',launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE},screenshot:'only-on-failure'},
  webServer:[
    {command:'../.venv-2/bin/python -m uvicorn planning_legacy_browser_app:app --app-dir ../tests --host 127.0.0.1 --port 18020 --no-access-log',url:'http://127.0.0.1:18020/api/healthcheck',reuseExistingServer:false,env:{PYTHONPATH:'..',LUCKY_DEMO_DIR:process.env.LUCKY_DEMO_DIR||'/tmp/lucky2-browser-isolated'}},
    {command:'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5179 --strictPort',url:'http://127.0.0.1:5179',reuseExistingServer:false,env:{LUCKY_API_TARGET:'http://127.0.0.1:18020'}}
  ]
});
