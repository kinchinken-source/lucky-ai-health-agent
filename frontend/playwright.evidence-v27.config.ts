import {defineConfig} from '@playwright/test';
const root=process.env.LUCKY_EVIDENCE_TEST_ROOT;
if(!root?.startsWith('/tmp/lucky-evidence-v27-'))throw Error('Isolated evidence root required');
export default defineConfig({testDir:'./e2e',testMatch:'evidence-v27.spec.ts',workers:1,retries:0,timeout:120000,
 outputDir:root+'/browser-artifacts',reporter:[['list'],['json',{outputFile:root+'/browser-results.json'}]],
 use:{baseURL:'http://127.0.0.1:5937',viewport:{width:390,height:844},trace:'off',screenshot:'only-on-failure',
 launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE}},
 webServer:[
 {command:'../.venv-2/bin/python -B -m uvicorn scripts.evidence.browser_app:app --app-dir .. --host 127.0.0.1 --port 19327 --no-access-log',
 url:'http://127.0.0.1:19327/api/healthcheck',reuseExistingServer:false,
 env:{PYTHONPATH:'..',LUCKY_EVIDENCE_TEST_ROOT:root,LUCKY_SYNTHETIC:'1',LUCKY_EVIDENCE_CORE_ENABLED:'1',LUCKY_RAG_INDEX_DIR:root+'/expanded-index-2',HF_HUB_OFFLINE:'1',TRANSFORMERS_OFFLINE:'1'}},
 {command:'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5937 --strictPort',url:'http://127.0.0.1:5937',reuseExistingServer:false,
 env:{LUCKY_API_TARGET:'http://127.0.0.1:19327'}}]});
