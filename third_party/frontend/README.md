# Composants CSS de la console

Le CSS servi dans `cozmonaute/static/style.css` est construit depuis
`frontend/styles.css` et les classes du HTML/JavaScript de la console.
Les paquets sont téléchargés depuis le registre npm public ; leurs versions,
archives et intégrités sont verrouillées par `package-lock.json`.

| Paquet | Version | Licence fournie par le paquet | Copie conservée |
| --- | --- | --- | --- |
| `tailwindcss` | 4.3.5 | MIT, Tailwind Labs, Inc. | [tailwindcss.LICENSE](tailwindcss.LICENSE) |
| `daisyui` | 5.7.50 | MIT, Pouya Saadeghi | [daisyui.LICENSE](daisyui.LICENSE) |
| `@tailwindcss/cli` | 4.3.5 | MIT, Tailwind Labs, Inc. | [tailwindcss-cli.LICENSE](tailwindcss-cli.LICENSE) |

Ces textes sont copiés à l'identique des trois archives installées, sans
modification. Conserver les notices de Tailwind et daisyUI avec le CSS distribué.
Le CLI et ses dépendances servent uniquement à construire la feuille ; ni
`node_modules` ni leurs exécutables natifs ne sont nécessaires au serveur Python.
Une distribution de la chaîne de construction elle-même demanderait de conserver
également les notices de ses dépendances transitives.

Les styles de disposition et le thème `cozmo` sont propres à cette console.
Les licences de ces composants ne choisissent pas celle du code du projet et
ne règlent pas la provenance de ses autres dépendances.

Sources : [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss),
[daisyUI](https://github.com/saadeghi/daisyui).
