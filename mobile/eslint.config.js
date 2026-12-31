// https://docs.expo.dev/guides/using-eslint/
const { defineConfig } = require('eslint/config');
const expoConfig = require('eslint-config-expo/flat');

module.exports = defineConfig([
  expoConfig,
  {
    ignores: ['dist/*'],
  },
  {
    rules: {
      // Charger une donnée ou lire un état externe au montage passe par un effet : c'est le rôle de useQuery.
      'react-hooks/set-state-in-effect': 'off',
    },
  },
]);
