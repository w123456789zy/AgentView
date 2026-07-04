import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'Login',
      component: () => import('@/pages/LoginPage.vue'),
    },
    {
      path: '/projects',
      name: 'Projects',
      component: () => import('@/pages/ProjectsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/workspace/:id',
      name: 'Workspace',
      component: () => import('@/pages/WorkspacePage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/:pathMatch(.*)*',
      redirect: '/projects',
    },
  ],
})

// Route guard
router.beforeEach((to, _from, next) => {
  const token = localStorage.getItem('agentview_token')
  if (to.meta.requiresAuth && !token) {
    next('/login')
  } else if (to.path === '/login' && token) {
    next('/projects')
  } else {
    next()
  }
})

export default router