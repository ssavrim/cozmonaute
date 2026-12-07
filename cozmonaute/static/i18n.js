"use strict";
function messageText(message) { return typeof message === 'function' ? message() : message; }
let uiLanguage = 'en';
let uiCatalog = {};
let languageRequest = 0;
let languagePending = null;
const i18nBindings = new Map();
let i18nBindingUpdates = 0;
const i18nRenderers = new Set();
function t(message, params = {}) {
    return (Object.hasOwn(uiCatalog, message) ? uiCatalog[message] : message).replace(/\{([A-Za-z_][A-Za-z0-9_]*)\}/g, (placeholder, key) => Object.hasOwn(params, key) ? String(params[key]) : placeholder);
}
function i18nBind(element, property, render) {
    // Polling replaces lists frequently; detached rows must not accumulate for a whole session.
    if (++i18nBindingUpdates % 200 === 0) {
        for (const element of i18nBindings.keys())
            if (element.isConnected === false)
                i18nBindings.delete(element);
    }
    let bindings = i18nBindings.get(element);
    if (!bindings) {
        bindings = new Map();
        i18nBindings.set(element, bindings);
    }
    const value = render();
    bindings.set(property, { render, value });
    if (property === 'textContent')
        element.textContent = value;
    else
        element.setAttribute(property, value);
}
function i18nText(element, render) { i18nBind(element, 'textContent', render); }
function i18nAttribute(element, attribute, render) { i18nBind(element, attribute, render); }
function onLanguageChange(render) { i18nRenderers.add(render); }
function applyTranslations() {
    document.documentElement.lang = uiLanguage;
    for (const [element, bindings] of i18nBindings) {
        if (element.isConnected === false) {
            i18nBindings.delete(element);
            continue;
        }
        for (const [property, binding] of bindings) {
            const current = property === 'textContent' ? element.textContent : element.getAttribute(property);
            // A server message or user edit has replaced this local message.
            if (current !== binding.value) {
                bindings.delete(property);
                continue;
            }
            const value = binding.value = binding.render();
            if (property === 'textContent')
                element.textContent = value;
            else
                element.setAttribute(property, value);
        }
    }
    document.querySelectorAll('#interface-language').forEach(select => { select.value = uiLanguage; });
}
function registerStaticTranslations() {
    document.querySelectorAll('[data-i18n]').forEach(element => {
        const source = element.dataset.i18n || element.textContent?.trim() || '';
        element.dataset.i18nOriginal = source;
        i18nText(element, () => {
            const translated = t(source);
            return element.hasAttribute('data-i18n-robot') ? translated.replace(/\bCozmo\b/g, () => robotName()) : translated;
        });
    });
    document.querySelectorAll('[data-i18n-attr]').forEach(element => {
        for (const attribute of (element.dataset.i18nAttr || '').split(',')) {
            const source = element.getAttribute(attribute) || '';
            element.setAttribute('data-i18n-original-' + attribute, source);
            i18nAttribute(element, attribute, () => t(source));
        }
    });
}
function renderRobotCopies() {
    document.querySelectorAll('[data-i18n-robot]').forEach(element => {
        const binding = i18nBindings.get(element)?.get('textContent');
        if (!binding || element.textContent !== binding.value)
            return;
        i18nText(element, () => t(element.dataset.i18nOriginal || element.dataset.i18n || '').replace(/\bCozmo\b/g, () => robotName()));
    });
}
async function setUILanguage(code) {
    if (!['en', 'fr'].includes(code) || (code === uiLanguage && !languagePending))
        return;
    if (languagePending === code)
        return;
    const request = ++languageRequest;
    languagePending = code;
    try {
        const response = await fetch('/api/locale/' + code);
        if (!response.ok)
            throw new Error(t('Could not load the language.'));
        const catalog = await response.json();
        if (request !== languageRequest)
            return;
        uiCatalog = catalog;
        uiLanguage = code;
        applyTranslations();
        for (const render of i18nRenderers)
            render();
    }
    finally {
        if (request === languageRequest)
            languagePending = null;
    }
}
async function initializeLanguage() {
    registerStaticTranslations();
    const select = document.getElementById('interface-language');
    if (select) {
        select.onchange = async () => {
            select.disabled = true;
            try {
                const response = await fetch('/api/language', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ language: select.value }) });
                const result = await response.json();
                if (!response.ok)
                    throw new Error(result.error || t('Could not save the language.'));
                await setUILanguage(result.language);
                document.getElementById('language-status').textContent = '';
            }
            catch (error) {
                select.value = uiLanguage;
                document.getElementById('language-status').textContent = error.message;
            }
            finally {
                select.disabled = false;
            }
        };
    }
    try {
        const response = await fetch('/api/language');
        if (!response.ok)
            return;
        const result = await response.json();
        if (select && Array.isArray(result.supported)) {
            select.replaceChildren(...result.supported.map(language => {
                const option = document.createElement('option');
                option.value = language.code;
                option.textContent = language.name;
                return option;
            }));
            select.value = result.language;
        }
        // Fetch English too: the server is the catalog authority for either language.
        if (result.language === uiLanguage)
            uiCatalog = await (await fetch('/api/locale/' + uiLanguage)).json();
        else
            await setUILanguage(result.language);
        applyTranslations();
    }
    catch (_) { /* English remains available when the console cannot be reached. */ }
}
document.addEventListener('DOMContentLoaded', () => { void initializeLanguage(); });
