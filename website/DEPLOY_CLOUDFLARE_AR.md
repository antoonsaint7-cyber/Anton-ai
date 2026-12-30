# نشر موقع ANTON على Cloudflare Pages مجاناً

هذا مجلد موقع ثابت HTML، ولا يحتاج Node أو React أو أمر build.

## إعداد Cloudflare Pages

1. افتح https://dash.cloudflare.com وسجّل الدخول أو أنشئ حساباً مجانياً.
2. افتح **Workers & Pages** ثم **Create application** ثم اختر **Pages**.
3. اختر **Import an existing Git repository** واربط GitHub.
4. امنح Cloudflare صلاحية الوصول إلى مستودع `antoonsaint7-cyber/Anton-ai` فقط إن ظهر اختيار نطاق الصلاحيات.
5. اختر المستودع ثم **Begin setup**.
6. أدخل الإعدادات التالية:

| الإعداد | القيمة |
|---|---|
| Project name | `anton-ai-agent` (أو اسم متاح تختاره) |
| Production branch | `main` |
| Framework preset | `None` |
| Build command | اتركه فارغاً |
| Build output directory | `website` |
| Root directory | اتركه فارغاً |

7. اضغط **Save and Deploy** وانتظر انتهاء أول عملية نشر.
8. سيظهر عنوان عام بالشكل `https://<project-name>.pages.dev`.

بعد الربط، أي تحديث تدفعه إلى فرع `main` سيؤدي إلى نشر تلقائي جديد.

## ملاحظات مهمة

- استضافة الموقع التعريفي الثابتة متاحة على خطة Cloudflare Pages المجانية.
- لا تحتاج إلى شراء نطاق؛ عنوان `pages.dev` مجاني.
- هذه الاستضافة تنشر ملفات الموقع التعريفي فقط، ولا تشغّل Python/FastAPI أو Playwright.
- لا تضع Gemini API key أو كلمات مرور أو أسرار في ملفات `website/`.
- لا تنشر Backend على الإنترنت العام قبل إضافة مصادقة قوية، HTTPS، حماية API، وحدود استخدام مناسبة.
- زر "فتح واجهة الوكيل" يشير إلى `http://127.0.0.1:8000`، ولذلك يعمل فقط إذا كان Backend يعمل على نفس جهاز الزائر؛ لا يجعل الوكيل مستضافاً على Cloudflare.

## توثيق Cloudflare الرسمي

- https://developers.cloudflare.com/pages/get-started/git-integration/
- https://developers.cloudflare.com/pages/framework-guides/deploy-anything/
