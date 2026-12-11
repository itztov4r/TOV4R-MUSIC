# tov4r
بوت مستقل. الاسم المقترح tov4r والوصف «البوت الرسمي ديال tov4r». الإشعارات كتمشي لمول السيرفر. كيعد الميساجات بلا ما يخزن المحتوى. الأعضاء والفوكال وتغييرات الإدارة كيبانو فالخاص فدفعات. خاص البوت يبقى شاعل.

## Installation
1. Crée une **nouvelle application** sur https://discord.com/developers/applications et nomme son bot tov4r. Active Server Members Intent dans Bot. Installe-la sur ton serveur avec les scopes bot et applications.commands et les permissions View Channels, View Audit Log et Manage Channels.
2. Installe Python 3.11+ et ouvre un terminal dans le dossier décompressé. Lance `python -m pip install -r requirements.txt`.
3. Crée un fichier nommé .env dans ce dossier avec les deux lignes suivantes, en remplaçant les valeurs. L’ID du serveur se copie depuis Discord après activation du mode développeur. Garde le token dans ton environnement privé.
   
       DISCORD_TOKEN=token_de_la_nouvelle_application
       GUILD_ID=id_du_serveur

4. Lance `python bot.py`. Autorise les DM du serveur. Envoie un message puis vérifie la réception du récapitulatif. Tape /achw9e3 pour les dix derniers événements, /fikra pour obtenir une proposition, puis /gadha numero:1 avec le vrai numéro pour la faire exécuter. Les commandes sont réservées au propriétaire du serveur. Le résultat arrive aussi par DM.
5. Pour tourner en continu, utilise une instance unique du bot et un dossier DATA_DIR persistant. Une proposition expire après 24 h sans approbation. Les événements sont purgés au fil de l'activité après sept jours.

## Contrôle depuis un assistant compatible MCP local
Le pont bridge.py fonctionne en stdio. Configure un client MCP privé avec la commande Python de ton environnement, l'argument chemin_absolu/bridge.py et les variables GUILD_ID et DATA_DIR (chemin absolu du même dossier que le bot). Le pont utilise la base partagée, seul bot.py a besoin du token. L'accès local au pont donne la capacité d'approuver. Ne le partage pas. Le client peut consulter recent_activity, présenter suggest_change, lancer approve_change après accord et vérifier change_status. Ce ZIP n'ajoute pas automatiquement un connecteur à ChatGPT. Le pont local ne fournit pas de point d'accès distant.

Les propositions disponibles créent un seul salon vocal gaming-night ou un salon texte introductions ou clip-of-the-day, selon le signal le plus fréquent. Un salon du même nom et type est réutilisé. Le bot peut observer uniquement les événements reçus pendant sa connexion dans le serveur configuré.

## Railway
Ce service reprend l'application Discord de TOV4R-MUSIC. La connexion utilise DISCORD_TOKEN et GUILD_ID du service existant. Le bot tente de prendre le surnom tov4r sur ce serveur. Active Server Members Intent côté Discord et MEMBER_EVENTS=1 côté Railway pour les arrivées et départs de membres. Les autres catégories fonctionnent sans cet intent. Une proposition est envoyée au propriétaire au plus une fois par jour après observation d'activité. Pour conserver les données entre déploiements, monte un volume et définis DATA_DIR sur ce chemin.
