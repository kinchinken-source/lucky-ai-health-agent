import {defineConfig} from '@playwright/test';
import base from './playwright.r0r1b.config';
const root=process.env.LUCKY26_REGRESSION_ROOT;
if(!root?.startsWith('/tmp/lucky26-regression-'))throw Error('Dedicated regression root required');
export default defineConfig({...base,outputDir:root+'/browser',reporter:[['list'],['json',{outputFile:root+'/results.json'}]],use:{...base.use,baseURL:'http://127.0.0.1:5926',launchOptions:{executablePath:process.env.LUCKY_BROWSER_EXECUTABLE}},webServer:[
 {command:'../.venv-2/bin/python -B -m uvicorn browser_app:app --app-dir ../tests --host 127.0.0.1 --port 18526 --no-access-log',url:'http://127.0.0.1:18526/api/healthcheck',reuseExistingServer:false,env:{PYTHONPATH:'..',LUCKY_DB_PATH:root+'/synthetic.sqlite',LUCKY_SYNTHETIC:'1',LUCKY_SYNTHETIC_DATE:'2026-11-14',LUCKY_PLANNING_ENABLED:'0',LUCKY_TASKS_ENABLED:'0',LUCKY_RAG_INDEX_DIR:root+'/rag',HF_HUB_OFFLINE:'1',TRANSFORMERS_OFFLINE:'1',TOKENIZERS_PARALLELISM:'false'}},
 {command:'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5926 --strictPort',url:'http://127.0.0.1:5926',reuseExistingServer:false,env:{LUCKY_API_TARGET:'http://127.0.0.1:18526'}}
]});
