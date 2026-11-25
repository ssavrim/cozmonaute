"use strict";
// Nom de l'appli et thème clair/sombre. Chargé dans <head> pour éviter un flash du mauvais thème.
(() => {
    const root = document.documentElement;
    const meta = (name) => document.querySelector(`meta[name="${name}"]`)?.content || '';
    const name = meta('application-name'), tagline = meta('app-tagline');
    if (name)
        document.title = name;
    const THEMES = { auto: { next: 'atelier', label: 'Thème automatique' }, atelier: { next: 'regard', label: 'Thème clair' }, regard: { next: 'auto', label: 'Thème sombre' } };
    const ICONS = {
        auto: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>',
        atelier: '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.8 1.8M16.9 16.9l1.8 1.8M5.3 18.7l1.8-1.8M16.9 7.1l1.8-1.8"/>',
        regard: '<path d="M19.5 14.5A8 8 0 0 1 9.5 4.5a8 8 0 1 0 10 10z"/>'
    };
    const load = (key) => { try {
        return localStorage.getItem(key);
    }
    catch (_) {
        return null;
    } };
    const save = (key, value) => { try {
        localStorage.setItem(key, value);
    }
    catch (_) { } };
    const stored = load('theme') || 'auto';
    let theme = Object.hasOwn(THEMES, stored) ? stored : 'auto';
    const apply = () => { if (theme === 'auto')
        root.removeAttribute('data-theme');
    else
        root.dataset.theme = theme; };
    apply();
    // Mode simple par défaut ; le mode avancé montre diagnostic et détails radio.
    let advanced = load('mode') === 'advanced';
    const applyMode = () => { if (advanced)
        root.dataset.mode = 'advanced';
    else
        root.removeAttribute('data-mode'); };
    applyMode();
    // Installation comme appli (navigateurs qui le proposent, en HTTPS ou sur ce PC).
    let installPrompt = null;
    window.addEventListener('beforeinstallprompt', event => {
        event.preventDefault();
        installPrompt = event;
        const button = document.getElementById('install-app');
        if (button)
            button.hidden = false;
    });
    window.addEventListener('appinstalled', () => {
        installPrompt = null;
        const button = document.getElementById('install-app');
        if (button)
            button.hidden = true;
    });
    document.addEventListener('DOMContentLoaded', () => {
        document.querySelectorAll('[data-app-name]').forEach(el => { el.textContent = name; });
        document.querySelectorAll('[data-app-tagline]').forEach(el => { el.textContent = tagline; });
        const brand = document.querySelector('.brand');
        if (brand && name)
            brand.setAttribute('aria-label', name + ', accueil');
        const mode = document.getElementById('mode-toggle');
        if (mode) {
            mode.setAttribute('aria-pressed', String(advanced));
            mode.addEventListener('click', () => {
                advanced = !advanced;
                applyMode();
                save('mode', advanced ? 'advanced' : 'simple');
                mode.setAttribute('aria-pressed', String(advanced));
            });
        }
        const install = document.getElementById('install-app');
        if (install) {
            install.hidden = !installPrompt;
            install.addEventListener('click', async () => {
                if (!installPrompt)
                    return;
                installPrompt.prompt();
                await installPrompt.userChoice.catch(() => null);
                installPrompt = null;
                install.hidden = true;
            });
        }
        const button = document.getElementById('theme-toggle');
        if (!button)
            return;
        const render = () => {
            const label = THEMES[theme].label + ' — changer';
            button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[theme]}</svg>`;
            button.setAttribute('aria-label', label);
            button.title = label;
        };
        render();
        button.addEventListener('click', () => {
            theme = THEMES[theme].next;
            apply();
            render();
            save('theme', theme);
        });
    });
})();
