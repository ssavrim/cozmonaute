# 5. Le Studio

[← Explorer](04-explorer.md) · [Sommaire](README.md) · [Réglages et mémoire →](06-reglages-memoire.md)

Le **Studio** a trois onglets : **Demander**, **Expressions** et **Créations**.
Décris une petite séquence en français, joue une expression ou retrouve une idée
que tu as enregistrée. Rien ne part vers Cozmo avant **Lancer** ou **Jouer**.

## Demander

![Demander sur téléphone : une demande et les exemples.](img/05-studio-mobile.png)

*① Ta demande. ② Proposer les étapes. Tu peux aussi toucher un exemple pour remplir la demande.*

1. Écris ce que Cozmo doit faire, par exemple : *« Joue un bonjour, lève la tête et dis “Coucou !” »* (2 000 caractères au plus), ou touche un exemple.
2. Touche **Proposer les étapes**. L’assistant prépare et valide les étapes sans rien lancer ; cela fonctionne aussi sans robot relié.
3. Relis les étapes et leurs limites : déplacements courts et lents, distance et angle non garantis, attentes limitées dans le temps ; un visage non trouvé interrompt la suite.
4. Touche **Lancer** pour les exécuter sur Cozmo connecté et éveillé, ou **Enregistrer dans mes créations** pour les conserver sans les lancer.
5. **Changer ma demande** ramène à la saisie. Modifier la demande annule la proposition précédente.

![Demande et proposition côte à côte sur ordinateur.](img/05-studio-bureau.png)

*① Ta demande. ② Proposer les étapes. ③ Lancer. ④ Enregistrer dans mes créations.*

![La proposition sur téléphone, avec ses trois actions.](img/05-studio-proposition-mobile.png)

*① Lancer. ② Enregistrer dans mes créations. ③ Changer ma demande.*

![La proposition dans le thème sombre.](img/05-studio-sombre.png)

**Arrêt**, toujours visible, annule la séquence, la préparation des cubes et
l’analyse en cours. Une réponse tardive ne lance rien. Le compagnon se met en
pause pendant une séquence et reprend seul ensuite ; après Arrêt, utilise
**Reprendre** dans Compagnon pour lui permettre de bouger à nouveau.

Seules des étapes connues sont exécutées : roues, tête, bras, parole, recherche de
visage, attentes, lumières, expressions et sons. Limites : **128 étapes et 60 secondes**.
La parole utilise [la voix choisie dans les réglages](06-reglages-memoire.md#la-voix).

> **Attention.** Fais jouer une séquence **au sol, dans un espace dégagé et sous surveillance**. La protection de mouvement s’applique, comme pour le pilotage. Une recherche de visage active la caméra ; les images restent sur cet ordinateur.

### Les cubes se préparent tout seuls

Décris les cubes dans ta demande, par exemple : *« Allume le cube 2 en bleu,
attends que je le tapote, puis allume le cube 3 en vert. »* L’assistant choisit les
numéros des cubes dans les étapes ; sans numéro, un cube connecté est utilisé.
Au lancement, l’application connecte les cubes nécessaires et les fait clignoter
pendant deux secondes pour que tu les reconnaisses. Aucun sélecteur n’est nécessaire.

Si un cube manque, un message indique lequel réveiller. Secoue-le, puis touche à
nouveau **Lancer** ou **Jouer**. La recherche est limitée dans le temps et Arrêt
l’annule aussi. Ces règles s’appliquent également aux créations importées.

### Si l’assistant est indisponible

Une phrase le signale dans Demander. **Expressions** et **Créations** restent
accessibles : aucun assistant n’est nécessaire pour jouer ce qui est déjà prêt.
L’icône des réglages dans la navigation ouvre **Réglages → Moteur LLM** :

- **Automatique** : utilise une commande installée et connectée, puis l’API configurée selon disponibilité.
- **Claude** ou **Codex** : la commande doit être installée sur l’ordinateur qui lance Cozmonaute et déjà authentifiée dans un terminal.
- **API LLM** : protocole compatible OpenAI ou Anthropic, adresse de base, modèle et clé si besoin (facultative pour un serveur local).

![Réglages de l’assistant.](img/05-reglages-moteur-bureau.png)

*① Le moteur. ② Enregistrer les réglages.*

> **Attention.** Installé sur ton ordinateur ne veut pas dire « fonctionne sans Internet » : **ta demande est envoyée au moteur que tu as choisi**, qui peut utiliser Internet. **Aucune image de la caméra** ne lui est transmise. La clé API est gardée sur ton ordinateur et n’est jamais renvoyée au navigateur. Aucune clé ni aucun modèle ne sont fournis par Cozmonaute.

## Expressions

![La bibliothèque Expressions sur ordinateur.](img/05-studio-expressions-bureau.png)

*① Rechercher. ② Tout voir, pour parcourir le catalogue complet.*

Choisis **Animations** ou **Sons**, puis **touche une carte pour la jouer**. La
courte grille **Favoris** propose des entrées présentes dans ton catalogue.
**Tout voir** ouvre la bibliothèque complète ; la recherche retrouve aussi les
entrées au-delà des favoris. Sans ressources d’origine, les expressions et sons
inclus restent disponibles.

![Expressions sur téléphone.](img/05-studio-expressions-mobile.png)

Les roues ne bougent que si tu coches **Autoriser les roues**, au sol et sous
surveillance. La lecture demande un Cozmo connecté et attend la fin d’une autre
activité. Pour lui faire dire une phrase, demande-la dans une séquence de
l’onglet Demander. Le **volume du haut-parleur** se trouve dans **Réglages → Voix** ;
il indique la dernière valeur envoyée, car le volume actuel ne peut pas être lu.

## Créations

![Les créations de l’assistant sur ordinateur.](img/05-studio-creations-bureau.png)

*① Jouer. ② Exporter. ③ Importer un fichier .json.*

La liste contient uniquement les séquences de l’assistant que tu as enregistrées
ou importées. Chaque carte donne le **nom**, le **nombre d’étapes** et la **date**.

- **Jouer** prépare les cubes puis lance les étapes sur Cozmo éveillé et connecté, avec la même protection des mouvements et Arrêt.
- **Exporter** télécharge un fichier **.json** que tu peux garder ou partager.
- **Supprimer** demande une confirmation dans la carte : **Supprimer** efface la création ; **Annuler** la conserve.
- **Importer un fichier .json** ouvre le choix de fichier. L’application le valide avec exactement les mêmes règles qu’une proposition, puis l’ajoute à la liste **sans rien lancer**. Un fichier invalide est refusé avec un message.

![Les créations sur téléphone.](img/05-studio-creations-mobile.png)

![Confirmation de suppression dans la carte.](img/05-studio-supprimer-mobile.png)

Le Studio garde **100 créations au plus**, chaque fichier faisant **64 Kio au plus**.
Un nom déjà utilisé reçoit un suffixe ; une importation ne remplace jamais une
création existante. Les fichiers restent dans le dossier local de données
`~/.local/share/cozmo-console/creations/studio/` (ou sous `XDG_DATA_HOME` ou
`COZMO_CREATIONS` si ces chemins sont personnalisés).

Les anciennes animations composées manuellement restent sur disque, dans leurs
dossiers historiques. Elles n’apparaissent plus dans cette liste. Le Studio ne
présente plus d’éditeur ni de panneau de texte parlé.

[← Explorer](04-explorer.md) · [Sommaire](README.md) · [Réglages et mémoire →](06-reglages-memoire.md)
