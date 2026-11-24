// Global Chart defaults for Dark Theme
if (typeof Chart !== 'undefined') {
    Chart.defaults.color = '#94a3b8';
    Chart.defaults.font.family = "'Inter', sans-serif";
    Chart.defaults.borderColor = 'rgba(255, 255, 255, 0.05)';
}

// Application State
let token = null;
let currentDays = 30;
let revenueChartInstance = null;
let categoryChartInstance = null;
let lastTrendData = [];
let activeForecastType = null; // null | 'ml' | 'prophet'
let showAnomalies = false;
let selectedCSVFile = null;

// DOM Helpers
const getEl = (id) => document.getElementById(id);

// Formatting helpers
const formatCurrency = (val) => new Intl.NumberFormat('en-US', { 
    style: 'currency', 
    currency: 'USD', 
    maximumFractionDigits: 0 
}).format(val || 0);

const formatNumber = (val) => new Intl.NumberFormat('en-US').format(val || 0);

// Toast Notification System
function showToast(message, type = 'info') {
    const container = getEl('toast-container');
    if (!container) return;

    const toast = document.createElement('div');
    toast.className = `toast toast-${type}`;
    const icon = type === 'success' ? '✅' : type === 'error' ? '❌' : 'ℹ️';
    toast.innerHTML = `<span>${icon}</span> <span>${message}</span>`;
    container.appendChild(toast);

    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transform = 'translateX(100%)';
        toast.style.transition = 'all 0.3s ease';
        setTimeout(() => toast.remove(), 300);
    }, 4000);
}

// Markdown Formatter for AI output
function formatMarkdown(text) {
    if (!text) return '';
    let html = text
        .replace(/^## (.*$)/gim, '<h4>$1</h4>')
        .replace(/^### (.*$)/gim, '<h5>$1</h5>')
        .replace(/\*\*(.*?)\*\*/gim, '<strong>$1</strong>')
        .replace(/^\- (.*$)/gim, '<li>$1</li>')
        .replace(/^\d+\.\s+(.*$)/gim, '<li>$1</li>')
        .replace(/\n\n+/g, '</p><p>');

    html = html.replace(/(<li>.*?<\/li>)+/gs, (match) => `<ul>${match}</ul>`);
    return `<p>${html}</p>`;
}

// 1. Authenticate with Demo Account
async function authenticate() {
    try {
        const formData = new URLSearchParams();
        formData.append('username', 'demo');
        formData.append('password', 'demo1234');

        let res = await fetch('/auth/token', {
            method: 'POST',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: formData
        });

        if (!res.ok) {
            res = await fetch('/auth/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username: 'demo', password: 'demo1234' })
            });
        }
        
        if (!res.ok) throw new Error(`HTTP ${res.status}: Authentication failed`);
        const data = await res.json();
        token = data.access_token;
        return true;
    } catch (err) {
        console.error("Authentication Error:", err);
        const loading = getEl('loading-overlay');
        if (loading) {
            loading.innerHTML = `
                <div style="background:#1e293b; padding:24px; border-radius:12px; border:1px solid #ef4444; max-width:420px; text-align:center;">
                    <p style="color:#ef4444; font-weight:bold; margin-bottom:8px;">Authentication Failed</p>
                    <p style="color:#94a3b8; font-size:0.875rem; margin-bottom:16px;">Make sure database has seeded user 'demo' / 'demo1234'.</p>
                    <button onclick="location.reload()" class="btn btn-primary">Retry</button>
                </div>
            `;
        }
        return false;
    }
}

// 2. Authenticated Fetch Helper
async function apiGet(endpoint) {
    const res = await fetch(endpoint, {
        headers: { 'Authorization': `Bearer ${token}` }
    });
    if (!res.ok) throw new Error(`API ${endpoint} returned HTTP ${res.status}`);
    return res.json();
}

async function apiPost(endpoint, body = null, isFormData = false) {
    const headers = { 'Authorization': `Bearer ${token}` };
    if (!isFormData && body) {
        headers['Content-Type'] = 'application/json';
    }
    const res = await fetch(endpoint, {
        method: 'POST',
        headers,
        body: isFormData ? body : (body ? JSON.stringify(body) : null)
    });
    if (!res.ok) {
        const errData = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(errData.detail || `HTTP ${res.status}`);
    }
    return res.json();
}

async function apiPut(endpoint, body = null) {
    const headers = { 
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
    };
    const res = await fetch(endpoint, {
        method: 'PUT',
        headers,
        body: body ? JSON.stringify(body) : null,
    });
    if (!res.ok) {
        const errData = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(errData.detail || `HTTP ${res.status}`);
    }
    return res.json();
}

// 3. Render Top KPI Cards
function renderKPIs(kpiData) {
    const lblRev = getEl('label-revenue');
    if (lblRev) lblRev.textContent = `Total Revenue (${currentDays}d)`;

    const kpiRev = getEl('kpi-revenue');
    if (kpiRev) kpiRev.textContent = formatCurrency(kpiData?.total_revenue);

    const kpiOrd = getEl('kpi-orders');
    if (kpiOrd) kpiOrd.textContent = formatNumber(kpiData?.total_orders);
    
    const kpiGrowth = getEl('kpi-growth');
    if (kpiGrowth) {
        const g = kpiData?.revenue_growth_pct ?? 0;
        kpiGrowth.textContent = `${g >= 0 ? '↑' : '↓'} ${Math.abs(g)}% vs prior`;
        kpiGrowth.className = `kpi-trend ${g >= 0 ? 'trend-up' : 'trend-down'}`;
    }

    const kpiProd = getEl('kpi-product');
    if (kpiProd) kpiProd.textContent = kpiData?.top_product || 'N/A';

    const kpiCat = getEl('kpi-category');
    if (kpiCat) kpiCat.textContent = kpiData?.top_region || kpiData?.top_category || 'Electronics';
}

// 4. Render Product Lists
function renderProductList(container, products, isDanger = false) {
    if (!container) return;
    container.innerHTML = '';
    
    if (!products || products.length === 0) {
        container.innerHTML = '<li class="list-item"><span class="item-name" style="color:var(--text-secondary)">No items found in this period</span></li>';
        return;
    }

    products.forEach((p, index) => {
        const li = document.createElement('li');
        li.className = 'list-item';
        const color = isDanger ? 'var(--danger)' : 'var(--accent-blue)';
        const prefix = isDanger ? '⚠️' : `#${index + 1}`;
        
        li.innerHTML = `
            <div class="item-info">
                <span class="item-name">${prefix} ${p.product_name}</span>
                <span class="item-category">${p.category}</span>
            </div>
            <div class="item-stats">
                <div class="item-revenue" style="color:${color}">${formatCurrency(p.total_revenue)}</div>
                <div class="item-quantity">${p.total_quantity} sold</div>
            </div>
        `;
        container.appendChild(li);
    });
}

// 5. Render Base Charts
function renderCharts(trendData = [], categoryData = []) {
    lastTrendData = trendData;
    activeForecastType = null;

    // Reset toggle buttons
    const btnMl = getEl('btn-toggle-ml-forecast');
    if (btnMl) btnMl.classList.remove('active');

    const btnStat = getEl('btn-toggle-forecast');
    if (btnStat) btnStat.classList.remove('active');

    const statusPill = getEl('forecast-status');
    if (statusPill) statusPill.style.display = 'none';

    // 5A. Revenue Chart
    const canvasRev = getEl('revenueChart');
    if (canvasRev) {
        const trendCtx = canvasRev.getContext('2d');
        if (revenueChartInstance) {
            revenueChartInstance.destroy();
        }
        
        const gradient = trendCtx.createLinearGradient(0, 0, 0, 320);
        gradient.addColorStop(0, 'rgba(59, 130, 246, 0.35)');
        gradient.addColorStop(1, 'rgba(59, 130, 246, 0.0)');

        revenueChartInstance = new Chart(trendCtx, {
            type: 'line',
            data: {
                labels: trendData.map(d => d.date),
                datasets: [{
                    label: 'Actual Revenue',
                    data: trendData.map(d => d.revenue),
                    borderColor: '#3b82f6',
                    backgroundColor: gradient,
                    borderWidth: 2,
                    pointBackgroundColor: trendData.map(d => (showAnomalies && d.anomaly) ? '#ef4444' : '#0b0f19'),
                    pointBorderColor: trendData.map(d => (showAnomalies && d.anomaly) ? '#ef4444' : '#3b82f6'),
                    pointBorderWidth: 2,
                    pointRadius: trendData.map(d => (showAnomalies && d.anomaly) ? 5 : 0),
                    pointHoverRadius: 6,
                    fill: true,
                    tension: 0.35
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: {
                    legend: { display: true, position: 'top', align: 'end' },
                    tooltip: {
                        backgroundColor: 'rgba(15, 23, 42, 0.95)',
                        titleFont: { size: 13, family: "'Inter', sans-serif" },
                        bodyFont: { size: 14, family: "'Inter', sans-serif", weight: 'bold' },
                        padding: 10,
                        cornerRadius: 8,
                        callbacks: {
                            label: (ctx) => `${ctx.dataset.label}: ${formatCurrency(ctx.raw)}`
                        }
                    }
                },
                scales: {
                    y: {
                        beginAtZero: true,
                        grid: { color: 'rgba(255, 255, 255, 0.05)' },
                        ticks: { callback: (val) => '$' + (val / 1000).toFixed(0) + 'k' }
                    },
                    x: {
                        grid: { display: false },
                        ticks: { maxTicksLimit: 12 }
                    }
                }
            }
        });
    }

    // 5B. Category Donut Chart
    const canvasCat = getEl('categoryChart');
    if (canvasCat) {
        const catCtx = canvasCat.getContext('2d');
        if (categoryChartInstance) {
            categoryChartInstance.destroy();
        }

        categoryChartInstance = new Chart(catCtx, {
            type: 'doughnut',
            data: {
                labels: categoryData.map(c => c.category),
                datasets: [{
                    data: categoryData.map(c => c.percentage),
                    backgroundColor: [
                        '#3b82f6', '#8b5cf6', '#10b981', '#f59e0b', '#ec4899', '#06b6d4'
                    ],
                    borderWidth: 0,
                    hoverOffset: 6
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: '70%',
                plugins: {
                    legend: {
                        position: 'right',
                        labels: { boxWidth: 12, usePointStyle: true, padding: 12 }
                    },
                    tooltip: {
                        backgroundColor: 'rgba(15, 23, 42, 0.95)',
                        callbacks: {
                            label: (ctx) => ` ${ctx.label}: ${ctx.raw}%`
                        }
                    }
                }
            }
        });
    }
}

// 6. Forecast Overlays: ML (Scikit-Learn) vs Statistical (Prophet / Holt-Winters)
async function toggleMLForecast() {
    if (!revenueChartInstance || !lastTrendData.length) return;
    const btn = getEl('btn-toggle-ml-forecast');
    const statusPill = getEl('forecast-status');

    if (activeForecastType === 'ml') {
        // Turn off
        resetChartForecast();
        return;
    }

    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-sm"></span> Predicting...';
    }

    try {
        const res = await apiGet('/ml/predict?horizon_days=14');
        applyForecastToChart(res.predictions, 'ML Ensemble: ' + res.model_type, '#c084fc', '#8b5cf6');
        activeForecastType = 'ml';

        if (btn) btn.classList.add('active');
        const btnStat = getEl('btn-toggle-forecast');
        if (btnStat) btnStat.classList.remove('active');

        if (statusPill) {
            statusPill.textContent = `Model: ${res.model_type} (MAE: $${res.metrics?.mae || 'N/A'})`;
            statusPill.style.display = 'inline-block';
        }

        renderMLForecastPresentation(res);
        showToast(`ML Forecast active: 14-day recursive prediction (${res.model_type})`, 'success');
    } catch (err) {
        console.error("ML Forecast Error:", err);
        showToast(`ML Forecast error: ${err.message}`, 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<span>🔮 ML Forecast</span>';
        }
    }
}

function renderMLForecastPresentation(res) {
    const box = getEl('forecast-presentation-box');
    if (!box) return;

    box.style.display = 'block';

    const metricsLabel = getEl('forecast-quick-metrics');
    if (metricsLabel) {
        metricsLabel.textContent = `Total: ${formatCurrency(res.total_projected_revenue)} | Peak: ${res.peak_day} (${formatCurrency(res.peak_revenue)}) | Weekend Lift: +${res.weekend_lift_pct}%`;
    }

    const narrativeBox = getEl('forecast-narrative-content');
    if (narrativeBox && res.executive_summary) {
        narrativeBox.innerHTML = formatMarkdown(res.executive_summary);
    }

    const tbody = getEl('forecast-table-tbody');
    if (tbody && res.predictions) {
        tbody.innerHTML = '';
        res.predictions.forEach(p => {
            const chgClass = p.change_vs_prior >= 0 ? 'trend-up' : 'trend-down';
            const chgSign = p.change_vs_prior >= 0 ? '+' : '';
            const badgeClass = p.day_type.includes('Peak') 
                ? 'badge-peak' 
                : (p.day_type.includes('Weekend') ? 'badge-weekend' : (p.day_type.includes('Low') ? 'badge-low' : 'badge-regular'));

            tbody.innerHTML += `
                <tr>
                    <td><strong>${p.date}</strong> <span style="color:var(--text-secondary)">(${p.day_name})</span></td>
                    <td style="color:#c084fc; font-weight:600;">${formatCurrency(p.predicted_revenue)}</td>
                    <td class="${chgClass}">${chgSign}${formatCurrency(p.change_vs_prior)}</td>
                    <td style="font-size:0.75rem; color:var(--text-secondary);">${formatCurrency(p.lower_bound)} to ${formatCurrency(p.upper_bound)}</td>
                    <td><span class="badge-tag ${badgeClass}">${p.day_type}</span></td>
                </tr>
            `;
        });
    }
}

async function toggleStatisticalForecast() {
    if (!revenueChartInstance || !lastTrendData.length) return;
    const btn = getEl('btn-toggle-forecast');
    const statusPill = getEl('forecast-status');

    if (activeForecastType === 'prophet') {
        // Turn off
        resetChartForecast();
        return;
    }

    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-sm"></span> Computing...';
    }

    try {
        const res = await apiGet('/forecast/revenue?horizon_days=14');
        const method = res.method === 'prophet' ? 'Prophet (95% CI)' : 'Holt-Winters Fallback';
        applyForecastToChart(res.forecast, method, '#60a5fa', '#3b82f6');
        activeForecastType = 'prophet';

        if (btn) btn.classList.add('active');
        const btnMl = getEl('btn-toggle-ml-forecast');
        if (btnMl) btnMl.classList.remove('active');

        if (statusPill) {
            statusPill.textContent = `Method: ${method}`;
            statusPill.style.display = 'inline-block';
        }
        showToast(`Statistical Forecast active: ${method}`, 'info');
    } catch (err) {
        console.error("Forecast Error:", err);
        showToast(`Forecast error: ${err.message}`, 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<span>📈 Prophet / HW</span>';
        }
    }
}

function resetChartForecast() {
    if (!revenueChartInstance) return;
    revenueChartInstance.data.labels = lastTrendData.map(d => d.date);
    revenueChartInstance.data.datasets = [revenueChartInstance.data.datasets[0]];
    revenueChartInstance.update();
    activeForecastType = null;

    const btnMl = getEl('btn-toggle-ml-forecast');
    if (btnMl) btnMl.classList.remove('active');

    const btnStat = getEl('btn-toggle-forecast');
    if (btnStat) btnStat.classList.remove('active');

    const statusPill = getEl('forecast-status');
    if (statusPill) statusPill.style.display = 'none';

    const presentationBox = getEl('forecast-presentation-box');
    if (presentationBox) presentationBox.style.display = 'none';
}

function applyForecastToChart(forecastPoints, labelName, forecastColor, boundColor) {
    const lastPoint = lastTrendData[lastTrendData.length - 1];
    const combinedLabels = [
        ...lastTrendData.map(d => d.date),
        ...forecastPoints.map(p => p.date)
    ];

    const histData = [
        ...lastTrendData.map(d => d.revenue),
        ...forecastPoints.map(() => null)
    ];

    const forecastData = [
        ...lastTrendData.slice(0, -1).map(() => null),
        lastPoint ? lastPoint.revenue : 0,
        ...forecastPoints.map(p => p.predicted_revenue)
    ];

    const upperData = [
        ...lastTrendData.slice(0, -1).map(() => null),
        lastPoint ? lastPoint.revenue : 0,
        ...forecastPoints.map(p => p.upper_bound)
    ];

    const lowerData = [
        ...lastTrendData.slice(0, -1).map(() => null),
        lastPoint ? lastPoint.revenue : 0,
        ...forecastPoints.map(p => p.lower_bound)
    ];

    revenueChartInstance.data.labels = combinedLabels;
    revenueChartInstance.data.datasets = [
        {
            label: 'Actual Revenue',
            data: histData,
            borderColor: '#3b82f6',
            backgroundColor: 'rgba(59, 130, 246, 0.15)',
            borderWidth: 2,
            pointRadius: lastTrendData.map(d => (showAnomalies && d.anomaly) ? 5 : 0),
            pointBackgroundColor: '#ef4444',
            fill: false,
            tension: 0.35
        },
        {
            label: labelName,
            data: forecastData,
            borderColor: forecastColor,
            borderDash: [5, 5],
            borderWidth: 2.5,
            pointRadius: 3,
            pointBackgroundColor: forecastColor,
            fill: false,
            tension: 0.35
        },
        {
            label: '95% Upper Bound',
            data: upperData,
            borderColor: 'rgba(192, 132, 252, 0.25)',
            borderWidth: 1,
            borderDash: [2, 2],
            pointRadius: 0,
            fill: false
        },
        {
            label: '95% Lower Bound',
            data: lowerData,
            borderColor: 'rgba(192, 132, 252, 0.25)',
            borderWidth: 1,
            borderDash: [2, 2],
            pointRadius: 0,
            fill: false
        }
    ];

    revenueChartInstance.update();
}

function toggleAnomalies() {
    showAnomalies = !showAnomalies;
    const btn = getEl('btn-toggle-anomalies');
    if (btn) btn.classList.toggle('active', showAnomalies);

    if (revenueChartInstance && revenueChartInstance.data.datasets[0]) {
        revenueChartInstance.data.datasets[0].pointRadius = lastTrendData.map(d => (showAnomalies && d.anomaly) ? 5 : 0);
        revenueChartInstance.data.datasets[0].pointBackgroundColor = lastTrendData.map(d => (showAnomalies && d.anomaly) ? '#ef4444' : '#0b0f19');
        revenueChartInstance.update();
    }

    const anomalyCount = lastTrendData.filter(d => d.anomaly).length;
    showToast(`Anomalies ${showAnomalies ? 'ON (' + anomalyCount + ' statistical spikes)' : 'OFF'}`, 'info');
}

// 7. Machine Learning Hub — Training & Metadata
async function loadMLModelInfo() {
    try {
        const info = await apiGet('/ml/model-info');
        const badge = getEl('ml-active-badge');

        if (!info.is_trained) {
            if (badge) badge.textContent = 'Status: Not Trained Yet';
            return;
        }

        if (badge) {
            badge.textContent = `Active Model: ${info.model_type}`;
            badge.style.color = '#c084fc';
            badge.style.borderColor = 'rgba(192, 132, 252, 0.4)';
        }

        const metricModel = getEl('metric-model');
        if (metricModel) metricModel.textContent = info.model_type || 'RandomForest';

        const metrics = info.metrics || {};
        const metricMae = getEl('metric-mae');
        if (metricMae) {
            metricMae.textContent = (metrics.mae !== undefined && metrics.mae !== null) 
                ? `$${metrics.mae.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` 
                : '--';
        }

        const metricRmse = getEl('metric-rmse');
        if (metricRmse) {
            metricRmse.textContent = (metrics.rmse !== undefined && metrics.rmse !== null) 
                ? `$${metrics.rmse.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2})}` 
                : '--';
        }

        const metricMape = getEl('metric-mape');
        if (metricMape) {
            metricMape.textContent = (metrics.mape !== undefined && metrics.mape !== null) 
                ? `${metrics.mape.toFixed(1)}%` 
                : '--';
        }

        renderFeatureImportanceBars(info.top_feature_importances);
    } catch (err) {
        console.warn("Could not load ML info:", err);
    }
}

function renderFeatureImportanceBars(importances) {
    const container = getEl('feature-bars-container');
    if (!container || !importances) return;

    container.innerHTML = '';
    const sorted = Object.entries(importances).slice(0, 6);

    sorted.forEach(([feature, pct]) => {
        const item = document.createElement('div');
        item.className = 'feature-bar-item';
        item.innerHTML = `
            <div class="feature-bar-header">
                <span class="feature-name">${feature}</span>
                <span class="feature-pct">${pct}%</span>
            </div>
            <div class="bar-track">
                <div class="bar-fill" style="width: ${Math.min(pct * 2, 100)}%;"></div>
            </div>
        `;
        container.appendChild(item);
    });
}

async function handleRetrainML() {
    const btn = getEl('btn-train-ml');
    const content = getEl('train-btn-content');
    const slider = getEl('holdout-slider');
    const testDays = slider ? parseInt(slider.value, 10) : 30;

    if (btn) {
        btn.disabled = true;
        if (content) content.innerHTML = '<span class="spinner-sm"></span> Competing Models Training...';
    }

    try {
        const res = await apiPost(`/ml/train?test_days=${testDays}`);
        showToast(`ML Training Complete! Selected: ${res.model_type} (Holdout MAE: $${res.metrics.mae})`, 'success');
        
        await loadMLModelInfo();

        if (activeForecastType === 'ml') {
            await toggleMLForecast(); // refresh forecast with new model
        }
    } catch (err) {
        console.error("Training Error:", err);
        showToast(`Training failed: ${err.message}`, 'error');
    } finally {
        if (btn) {
            btn.disabled = false;
            if (content) content.innerHTML = '🚀 Retrain ML Models';
        }
    }
}

// 8. Gemini AI Executive Insights
async function generateAIInsights() {
    const btnAi = getEl('btn-generate-ai');
    const contentBox = getEl('ai-content-box');
    if (!contentBox) return;

    if (btnAi) {
        btnAi.disabled = true;
        btnAi.innerHTML = '<span class="spinner-sm"></span> Consulting Gemini...';
    }

    contentBox.innerHTML = `
        <div style="display:flex; align-items:center; gap:10px;">
            <div class="spinner-sm" style="width:20px; height:20px; border-width:3px;"></div>
            <span>Analyzing sales momentum, weekend footfall, anomaly spikes, and category drivers with Google Gemini...</span>
        </div>
    `;

    try {
        const res = await apiGet(`/ai/insights?days=${currentDays}`);
        
        if (res.generated && res.narrative) {
            contentBox.innerHTML = formatMarkdown(res.narrative);
            showToast('Gemini narrative generated successfully', 'success');
        } else {
            const snap = res.context_snapshot || {};
            const kpi = snap.kpis || {};
            contentBox.innerHTML = `
                <div style="border-left: 3px solid #f59e0b; padding-left: 12px; margin-bottom: 12px;">
                    <strong style="color: #f59e0b;">AI Insights Summary:</strong> 
                    <span>${res.reason || "Context snapshot prepared from store transactions."}</span>
                </div>
                <h4>📊 Executive Snapshot for last ${snap.period_days || currentDays} days:</h4>
                <ul>
                    <li><strong>Total Revenue:</strong> ${formatCurrency(kpi.total_revenue)} with <strong>${kpi.revenue_growth_pct}%</strong> momentum.</li>
                    <li><strong>Order Volume:</strong> ${formatNumber(kpi.total_orders)} orders recorded.</li>
                    <li><strong>Top Selling Product:</strong> ${kpi.top_product || "N/A"}.</li>
                    <li><strong>Anomaly Spikes:</strong> ${snap.anomaly_dates && snap.anomaly_dates.length ? snap.anomaly_dates.join(", ") : "No statistical anomalies detected."}</li>
                </ul>
            `;
        }
    } catch (err) {
        console.error("AI Insights Error:", err);
        contentBox.innerHTML = `<p style="color:var(--danger)">Failed to generate insights: ${err.message}</p>`;
        showToast('AI Insights request failed', 'error');
    } finally {
        if (btnAi) {
            btnAi.disabled = false;
            btnAi.innerHTML = '<span>✨ Generate AI Insights</span>';
        }
    }
}

// 9. CSV Seeding Modal & Ingestion Logic
function initCSVModal() {
    const modal = getEl('csv-modal');
    const btnOpen = getEl('btn-open-csv');
    const btnClose = getEl('btn-close-modal');
    const btnCancel = getEl('btn-cancel-modal');
    const dropzone = getEl('dropzone');
    const fileInput = getEl('csv-file-input');
    const btnClear = getEl('btn-clear-file');
    const btnUpload = getEl('btn-upload-csv');
    const btnSeedSynthetic = getEl('btn-seed-synthetic');

    const openModal = () => {
        if (modal) {
            modal.classList.add('open');
            modal.style.display = 'flex';
        }
    };

    const closeModal = () => {
        if (modal) {
            modal.classList.remove('open');
            setTimeout(() => { modal.style.display = 'none'; }, 200);
        }
        clearSelectedFile();
    };

    if (btnOpen) btnOpen.addEventListener('click', openModal);
    if (btnClose) btnClose.addEventListener('click', closeModal);
    if (btnCancel) btnCancel.addEventListener('click', closeModal);

    // Click outside modal card to close
    if (modal) {
        modal.addEventListener('click', (e) => {
            if (e.target === modal) closeModal();
        });
    }

    // Dropzone events
    if (dropzone && fileInput) {
        dropzone.addEventListener('click', () => fileInput.click());

        dropzone.addEventListener('dragover', (e) => {
            e.preventDefault();
            dropzone.classList.add('dragover');
        });

        dropzone.addEventListener('dragleave', () => {
            dropzone.classList.remove('dragover');
        });

        dropzone.addEventListener('drop', (e) => {
            e.preventDefault();
            dropzone.classList.remove('dragover');
            if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                handleFileSelection(e.dataTransfer.files[0]);
            }
        });

        fileInput.addEventListener('change', (e) => {
            if (e.target.files && e.target.files.length > 0) {
                handleFileSelection(e.target.files[0]);
            }
        });
    }

    if (btnClear) btnClear.addEventListener('click', clearSelectedFile);

    // Upload CSV Action
    if (btnUpload) {
        btnUpload.addEventListener('click', async () => {
            if (!selectedCSVFile) return;
            const content = getEl('upload-btn-content');
            btnUpload.disabled = true;
            if (content) content.innerHTML = '<span class="spinner-sm"></span> Ingesting Transactions...';

            try {
                const formData = new FormData();
                formData.append('file', selectedCSVFile);

                const res = await apiPost('/upload-csv', formData, true);
                showToast(`✅ ${res.message}`, 'success');
                closeModal();

                // Reload entire dashboard to reflect new sales
                await loadDashboard(currentDays);
                await loadMLModelInfo();
            } catch (err) {
                console.error("CSV Upload Error:", err);
                showToast(`Upload failed: ${err.message}`, 'error');
            } finally {
                btnUpload.disabled = false;
                if (content) content.innerHTML = '⬆️ Import CSV Transactions';
            }
        });
    }

    // Reset & Seed Synthetic Data Shortcut
    if (btnSeedSynthetic) {
        btnSeedSynthetic.addEventListener('click', async () => {
            btnSeedSynthetic.disabled = true;
            btnSeedSynthetic.innerHTML = '<span class="spinner-sm"></span> Seeding 18 Months...';
            try {
                const res = await apiPost('/seed-synthetic?reset=true');
                showToast(`✅ ${res.message}`, 'success');
                closeModal();
                await loadDashboard(currentDays);
                await loadMLModelInfo();
            } catch (err) {
                showToast(`Seeding failed: ${err.message}`, 'error');
            } finally {
                btnSeedSynthetic.disabled = false;
                btnSeedSynthetic.innerHTML = '<span>🎲 Reset & Seed Synthetic Data</span>';
            }
        });
    }
}

function handleFileSelection(file) {
    if (!file.name.toLowerCase().endsWith('.csv')) {
        showToast('Please select a valid .csv file', 'error');
        return;
    }

    selectedCSVFile = file;
    const fileDetails = getEl('file-details');
    const selectedFilename = getEl('selected-filename');
    const selectedFilesize = getEl('selected-filesize');
    const btnUpload = getEl('btn-upload-csv');

    if (selectedFilename) selectedFilename.textContent = file.name;
    if (selectedFilesize) selectedFilesize.textContent = `${(file.size / 1024).toFixed(1)} KB`;
    if (fileDetails) fileDetails.style.display = 'flex';
    if (btnUpload) btnUpload.disabled = false;

    // Read and preview top 5 rows
    const reader = new FileReader();
    reader.onload = (e) => {
        const text = e.target.result;
        renderCSVPreview(text);
    };
    reader.readAsText(file);
}

function renderCSVPreview(csvText) {
    const previewContainer = getEl('preview-container');
    const thead = getEl('preview-thead');
    const tbody = getEl('preview-tbody');
    if (!previewContainer || !thead || !tbody) return;

    const lines = csvText.trim().split('\n').map(l => l.trim()).filter(l => l);
    if (lines.length < 2) return;

    const headers = lines[0].split(',').map(h => h.trim());
    thead.innerHTML = `<tr>${headers.map(h => `<th>${h}</th>`).join('')}</tr>`;

    tbody.innerHTML = '';
    const sampleRows = lines.slice(1, 6);
    sampleRows.forEach(row => {
        const cols = row.split(',').map(c => c.trim());
        tbody.innerHTML += `<tr>${cols.map(c => `<td>${c}</td>`).join('')}</tr>`;
    });

    previewContainer.style.display = 'block';
}

function clearSelectedFile() {
    selectedCSVFile = null;
    const fileInput = getEl('csv-file-input');
    if (fileInput) fileInput.value = '';

    const fileDetails = getEl('file-details');
    if (fileDetails) fileDetails.style.display = 'none';

    const previewContainer = getEl('preview-container');
    if (previewContainer) previewContainer.style.display = 'none';

    const btnUpload = getEl('btn-upload-csv');
    if (btnUpload) btnUpload.disabled = true;
}

// 9b. Viva Presentation Guide Modal
function initGuideModal() {
    const modal = getEl('guide-modal');
    const btnOpen = getEl('btn-open-guide');
    const btnClose = getEl('btn-close-guide');
    const btnCloseFooter = getEl('btn-close-guide-footer');

    const openModal = () => {
        if (modal) {
            modal.classList.add('open');
            modal.style.display = 'flex';
        }
    };

    const closeModal = () => {
        if (modal) {
            modal.classList.remove('open');
            setTimeout(() => { modal.style.display = 'none'; }, 200);
        }
    };

    if (btnOpen) btnOpen.addEventListener('click', openModal);
    if (btnClose) btnClose.addEventListener('click', closeModal);
    if (btnCloseFooter) btnCloseFooter.addEventListener('click', closeModal);

    if (modal) {
        modal.addEventListener('click', (e) => {
            if (e.target === modal) closeModal();
        });
    }
}

// 10. Load Dashboard for Selected Time Range
async function loadDashboard(days = 30) {
    currentDays = days;
    const loading = getEl('loading-overlay');
    if (loading) {
        loading.style.display = 'flex';
        loading.style.opacity = '1';
    }

    try {
        const [kpi, topProd, slowProd, trend, cats] = await Promise.all([
            apiGet(`/analytics/kpi-summary?days=${days}`),
            apiGet(`/analytics/top-products?days=${days}&limit=5`),
            apiGet(`/analytics/slow-moving-products?days=60&threshold=5`),
            apiGet(`/analytics/revenue-trend?days=${days}&flag_anomalies=true`),
            apiGet(`/analytics/category-breakdown?days=${days}`)
        ]);

        renderKPIs(kpi);
        renderProductList(getEl('top-products-list'), topProd);
        renderProductList(getEl('slow-products-list'), slowProd, true);
        renderCharts(trend, cats);

    } catch (err) {
        console.error("Dashboard Load Error:", err);
        showToast(`Failed to load analytics: ${err.message}`, 'error');
    } finally {
        if (loading) {
            loading.style.opacity = '0';
            setTimeout(() => { loading.style.display = 'none'; }, 250);
        }
    }
}

// 11. Event Setup
function setupEvents() {
    // Range Filter Buttons
    const filterBtns = document.querySelectorAll('.filter-btn');
    filterBtns.forEach(btn => {
        btn.addEventListener('click', (e) => {
            filterBtns.forEach(b => b.classList.remove('active'));
            e.currentTarget.classList.add('active');
            const days = parseInt(e.currentTarget.dataset.days, 10);
            loadDashboard(days);
        });
    });

    // Forecast Controls
    const btnMlForecast = getEl('btn-toggle-ml-forecast');
    if (btnMlForecast) btnMlForecast.addEventListener('click', toggleMLForecast);

    const btnStatForecast = getEl('btn-toggle-forecast');
    if (btnStatForecast) btnStatForecast.addEventListener('click', toggleStatisticalForecast);

    const btnAnomalies = getEl('btn-toggle-anomalies');
    if (btnAnomalies) btnAnomalies.addEventListener('click', toggleAnomalies);

    // Forecast Presentation Tabs (Written Brief vs Daily Table)
    const tabSummary = getEl('tab-btn-summary');
    const tabTable = getEl('tab-btn-table');
    const viewSummary = getEl('forecast-summary-view');
    const viewTable = getEl('forecast-table-view');

    if (tabSummary && tabTable) {
        tabSummary.addEventListener('click', () => {
            tabSummary.classList.add('active');
            tabTable.classList.remove('active');
            if (viewSummary) viewSummary.style.display = 'block';
            if (viewTable) viewTable.style.display = 'none';
        });

        tabTable.addEventListener('click', () => {
            tabTable.classList.add('active');
            tabSummary.classList.remove('active');
            if (viewTable) viewTable.style.display = 'block';
            if (viewSummary) viewSummary.style.display = 'none';
        });
    }

    // ML Hub Controls
    const slider = getEl('holdout-slider');
    const sliderVal = getEl('holdout-val');
    if (slider && sliderVal) {
        slider.addEventListener('input', (e) => {
            sliderVal.textContent = e.target.value;
        });
    }

    const btnTrainMl = getEl('btn-train-ml');
    if (btnTrainMl) btnTrainMl.addEventListener('click', handleRetrainML);

    // AI Insights
    const btnAi = getEl('btn-generate-ai');
    if (btnAi) btnAi.addEventListener('click', generateAIInsights);

    // CSV & Guide Modals
    initCSVModal();
    initGuideModal();

    // Quick Navigation Bar Highlights
    document.querySelectorAll('.quick-nav-link').forEach(link => {
        link.addEventListener('click', (e) => {
            document.querySelectorAll('.quick-nav-link').forEach(l => l.classList.remove('active'));
            e.currentTarget.classList.add('active');
        });
    });

    // Stock Recommendation Horizon Buttons
    const stockBtns = document.querySelectorAll('.stock-horizon-btn');
    stockBtns.forEach(btn => {
        btn.addEventListener('click', (e) => {
            stockBtns.forEach(b => b.classList.remove('active'));
            e.currentTarget.classList.add('active');
            const days = parseInt(e.currentTarget.dataset.days, 10);
            loadStockRecommendations(days);
        });
    });

    const btnRefreshStock = getEl('btn-refresh-stock');
    if (btnRefreshStock) {
        btnRefreshStock.addEventListener('click', () => loadStockRecommendations(currentStockHorizon));
    }
}

let currentStockHorizon = 14;

async function saveProductStock(productId, newQty, productName) {
    try {
        await apiPut(`/ml/update-stock/${productId}`, { current_stock: parseInt(newQty, 10) });
        showToast(`Updated ${productName} stock to ${newQty} units!`, 'success');
        await loadStockRecommendations(currentStockHorizon);
    } catch (err) {
        console.error("Save Stock Error:", err);
        showToast(`Failed to update stock: ${err.message}`, 'error');
    }
}

async function loadStockRecommendations(horizonDays = 14) {
    currentStockHorizon = horizonDays;
    const tbody = getEl('stock-table-tbody');
    if (!tbody) return;

    try {
        const res = await apiGet(`/ml/stock-recommendations?horizon_days=${horizonDays}`);

        // Update KPI Summary Cards
        const onHandEl = getEl('stock-on-hand-units');
        if (onHandEl) onHandEl.textContent = `${formatNumber(res.total_on_hand_units)} Units`;

        const onHandValEl = getEl('stock-on-hand-val');
        if (onHandValEl) onHandValEl.textContent = `${formatCurrency(res.total_inventory_value)} tied`;

        const targetEl = getEl('stock-total-units');
        if (targetEl) targetEl.textContent = `${formatNumber(res.total_recommended_units)} Units`;

        const netReorderEl = getEl('stock-net-reorder');
        if (netReorderEl) netReorderEl.textContent = `${formatNumber(res.total_net_reorder_units)} Units`;

        const capEl = getEl('stock-total-capital');
        if (capEl) capEl.textContent = formatCurrency(res.total_reorder_capital);

        const critEl = getEl('stock-critical-count');
        if (critEl) critEl.textContent = `${res.critical_reorder_count} Critical`;

        const deadSubEl = getEl('stock-dead-sub');
        if (deadSubEl) deadSubEl.textContent = `${res.dead_stock_count} Dead / Dormant`;

        tbody.innerHTML = '';
        if (!res.items || res.items.length === 0) {
            tbody.innerHTML = '<tr><td colspan="9" style="text-align:center; color:var(--text-secondary); padding:20px;">No product stock data available.</td></tr>';
            return;
        }

        res.items.forEach(item => {
            let badgeClass = 'badge-adequate';
            if (item.action_badge === 'STOCKOUT') badgeClass = 'badge-stockout';
            else if (item.action_badge === 'CRITICAL') badgeClass = 'badge-critical';
            else if (item.action_badge === 'REORDER') badgeClass = 'badge-reorder';
            else if (item.action_badge === 'OVERSTOCKED') badgeClass = 'badge-overstocked';
            else if (item.action_badge === 'LIQUIDATE') badgeClass = 'badge-liquidate';

            const netColor = item.net_reorder_units > 0 ? '#fbbf24' : 'var(--text-muted)';
            const netDisplay = item.net_reorder_units > 0 ? `+${item.net_reorder_units}` : '0';
            const spendDisplay = item.reorder_cost > 0 ? formatCurrency(item.reorder_cost) : '$0';

            tbody.innerHTML += `
                <tr>
                    <td>
                        <strong>${item.product_name}</strong>
                        <div style="font-size:0.75rem; color:var(--text-secondary)">${item.sku} · ${formatCurrency(item.unit_price)}/ea</div>
                    </td>
                    <td>${item.daily_velocity} /day</td>
                    <td>${item.expected_demand_units}</td>
                    <td style="color:#60a5fa;">+${item.safety_stock_units}</td>
                    <td style="color:#c084fc; font-weight:700; font-size:0.95rem;">${item.recommended_stock_units}</td>
                    <td>
                        <div class="stock-editor-wrap">
                            <input 
                                type="number" 
                                min="0" 
                                class="stock-num-input" 
                                value="${item.current_stock}" 
                                data-id="${item.product_id}" 
                                data-name="${item.product_name}"
                            >
                            <button 
                                class="btn-stock-save" 
                                data-id="${item.product_id}" 
                                data-name="${item.product_name}" 
                                title="Save on-hand stock"
                            >✓</button>
                        </div>
                    </td>
                    <td style="color:${netColor}; font-weight:700; font-size:0.95rem;">${netDisplay}</td>
                    <td style="color:${item.reorder_cost > 0 ? '#34d399' : 'var(--text-muted)'}; font-weight:600;">${spendDisplay}</td>
                    <td><span class="badge-tag ${badgeClass}">${item.urgency}</span></td>
                </tr>
            `;
        });

        // Attach listeners for stock quick-save
        tbody.querySelectorAll('.btn-stock-save').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const prodId = e.currentTarget.dataset.id;
                const prodName = e.currentTarget.dataset.name;
                const input = tbody.querySelector(`input.stock-num-input[data-id="${prodId}"]`);
                if (input) {
                    saveProductStock(prodId, input.value, prodName);
                }
            });
        });

        tbody.querySelectorAll('.stock-num-input').forEach(input => {
            input.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') {
                    const prodId = e.currentTarget.dataset.id;
                    const prodName = e.currentTarget.dataset.name;
                    saveProductStock(prodId, e.currentTarget.value, prodName);
                }
            });
        });

    } catch (err) {
        console.error("Stock Recommendation Error:", err);
        tbody.innerHTML = `<tr><td colspan="9" style="text-align:center; color:var(--danger); padding:20px;">Failed to load stock recommendations: ${err.message}</td></tr>`;
    }
}

// 12. Main Boot Sequence
async function boot() {
    setupEvents();
    const ok = await authenticate();
    if (!ok) return;

    await loadDashboard(30);
    await loadMLModelInfo();
    await loadStockRecommendations(14);
}

// Start on DOM ready
document.addEventListener('DOMContentLoaded', boot);
