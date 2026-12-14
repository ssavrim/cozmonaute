# Console CSS components

The build generates `cozmonaute/static/style.css` from `frontend/styles.css`
and the classes used in the console HTML and JavaScript. The packages come
from the public npm registry. `package-lock.json` pins their versions,
archive URLs and integrity hashes.

| Package | Version | Package licence | Local copy |
| --- | --- | --- | --- |
| `tailwindcss` | 4.3.5 | MIT, Tailwind Labs, Inc. | [tailwindcss.LICENSE](tailwindcss.LICENSE) |
| `daisyui` | 5.7.50 | MIT, Pouya Saadeghi | [daisyui.LICENSE](daisyui.LICENSE) |
| `@tailwindcss/cli` | 4.3.5 | MIT, Tailwind Labs, Inc. | [tailwindcss-cli.LICENSE](tailwindcss-cli.LICENSE) |

The licence texts are verbatim copies from the three installed packages.
Keep the Tailwind and daisyUI notices with the distributed CSS.
The CLI and its dependencies are only used to build the stylesheet.
The Python server runs without `node_modules` or native build tools.
Redistributing the build tools would also require keeping the notices
for their transitive dependencies.

The layout styles and themes are specific to this console. The component
licences do not determine the project licence or establish the provenance
of other dependencies.

Upstream projects include [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss)
and [daisyUI](https://github.com/saadeghi/daisyui).
