(function () {
  window.LoginPane = {
    props: ["onSuccess"],
    data() {
      return { username: "yarn01", password: "yarn01", error: "", loading: false };
    },
    methods: {
      fillViewer() {
        this.username = "viewer01";
        this.password = "viewer01";
        this.error = "";
      },
      async submit() {
        this.error = "";
        this.loading = true;
        try {
          await YarnApi.login(this.username, this.password);
          this.$emit("success");
        } catch (e) {
          this.error = e.message;
        } finally {
          this.loading = false;
        }
      },
    },
    template: `
      <div class="login-card">
        <h2>络筒染色纱批台</h2>
        <p style="color:var(--muted);font-size:0.9rem">主从分栏 · 染程时间线</p>
        <div class="field">
          <label>工号</label>
          <input v-model="username" autocomplete="username" />
        </div>
        <div class="field">
          <label>口令</label>
          <input v-model="password" type="password" autocomplete="current-password" />
        </div>
        <p class="err" v-if="error">{{ error }}</p>
        <button class="btn btn-primary" style="width:100%" :disabled="loading" @click="submit">
          {{ loading ? '登录中…' : '进入纱批台' }}
        </button>
        <button class="btn" style="width:100%;margin-top:8px;background:var(--cream-200)" @click="fillViewer">
          只读巡检账号 viewer01
        </button>
        <p style="color:var(--muted);font-size:0.78rem;margin-top:8px">只读账号可看全部页面，但记米会被鉴权拒绝。</p>
      </div>
    `,
  };
})();