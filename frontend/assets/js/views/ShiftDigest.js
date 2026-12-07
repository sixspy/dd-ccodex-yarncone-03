(function () {
  window.ShiftDigest = {
    data() {
      return { board: null, cuts: [], err: "" };
    },
    methods: {
      async load() {
        try {
          const [b, p] = await Promise.all([YarnApi.shiftBoard(), YarnApi.pendingCuts()]);
          this.board = b;
          this.cuts = p.items || [];
        } catch (e) {
          this.err = e.message;
        }
      },
    },
    mounted() {
      this.load();
    },
    template:
      '<div class="panel">' +
      '<div class="panel-head">班次摘要与裁切口</div>' +
      '<p class="err" v-if="err" style="padding:0 16px">{{ err }}</p>' +
      '<div class="detail-grid" v-if="board">' +
      '<div><h3>在制概况</h3>' +
      '<div class="kv" v-for="(cnt, st) in board.digest.by_status" :key="st">' +
      '<span class="k">{{ st }}</span><span>{{ cnt }} 批</span></div>' +
      '<p>含水偏高 {{ board.digest.moist_high }} 批 · 色牢待回 {{ board.digest.colorfast_wait }} 批</p>' +
      '<h3 style="margin-top:14px">空座行（保留拒绝原因）</h3>' +
      '<p style="color:var(--muted);font-size:0.82rem" v-if="!board.empty_seat_rows.length">本班无空座跳数。</p>' +
      '<div class="kv" v-for="row in board.empty_seat_rows" :key="row.lot_code + row.side" :style="row.tension_red ? \'color:var(--danger);font-weight:600\' : \'\'">' +
      '<span class="k">{{ row.lot_code }} {{ row.side === "left" ? "左" : "右" }}路</span>' +
      '<span>{{ row.reject_reason }}<span v-if="row.tension_red"> · 张力空读标红</span> · {{ row.meters_label }}</span></div>' +
      '</div>' +
      '<div><h3>已络完摘要</h3>' +
      '<p style="font-size:0.85rem">已落稳 {{ board.digest.wound_settled_codes.length }} 批 · 未落稳 {{ board.digest.winding_unsettled_codes.length }} 批</p>' +
      '<h3 style="margin-top:14px">待实现裁切（{{ cuts.length }}）</h3>' +
      '<ul style="font-size:0.85rem;max-height:360px;overflow:auto;padding-left:18px">' +
      '<li v-for="c in cuts" :key="c.id">{{ c.label }}</li></ul></div></div></div>',
  };
})();