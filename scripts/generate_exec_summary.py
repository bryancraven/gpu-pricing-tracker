#!/usr/bin/env python3
"""
Generate weekly executive summary for GPU market intelligence
Three different proposal formats for GPU vendor market tracking
"""

import sqlite3
from datetime import datetime, timedelta
import json
import csv
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email import encoders
import sys
import os
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv()
EMAIL_SENDER = os.environ.get("GMAIL_ADDRESS", "")
EMAIL_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "")

class ExecutiveSummaryGenerator:
    """Generate executive summaries for GPU market intelligence"""
    
    def __init__(self):
        self.db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pricing.db')
        self.t1_providers = ['aws', 'azure', 'gcp', 'oci']
        self.t2_providers = ['lambda_labs', 'coreweave', 'vultr', 'crusoe', 'vastai', 
                            'paperspace', 'runpod', 'verda', 'nebius']
        
        # GPU Categories for market segmentation
        self.hbm_gpus = ['H100_SXM', 'H200', 'B200', 'A100_SXM', 'MI300X', 'MI325X', 'GH200', 'GB200']
        self.gddr_gpus = ['L4', 'L40', 'L40S', 'A10G', 'T4', 'RTX_4090', 'RTX_3090']
        self.ai_asics = ['TPU_v5e', 'Trainium_v1', 'Inferentia_2', 'Gaudi_2']
        
    def get_current_pricing_data(self):
        """Get current week's pricing data"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        query = """
        SELECT 
            provider,
            gpu_type,
            instance_type,
            region,
            pricing_model,
            CASE 
                WHEN price_type = 'per_gpu' THEN price
                WHEN gpu_count > 0 THEN price / gpu_count
                ELSE price
            END as price_per_gpu,
            gpu_count,
            DATE(snapshot_date) as date
        FROM pricing_history
        WHERE DATE(snapshot_date) >= DATE('now', '-7 days')
        AND pricing_model = 'on_demand'
        AND gpu_type IS NOT NULL
        """
        
        cursor.execute(query)
        data = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return data
    
    def categorize_gpu(self, gpu_type):
        """Categorize GPU into market segment"""
        if gpu_type in self.hbm_gpus:
            return 'HBM Flagship'
        elif gpu_type in self.gddr_gpus:
            return 'GDDR Professional'
        elif gpu_type in self.ai_asics:
            return 'AI ASICs'
        else:
            return 'Other'
    
    def generate_proposal_1_competitive_landscape(self):
        """Proposal 1: T1 vs T2 Competitive Landscape by GPU Category"""
        df = self.get_current_pricing_data()
        df['category'] = df['gpu_type'].apply(self.categorize_gpu)
        df['tier'] = df['provider'].apply(lambda x: 'T1 CSP' if x in self.t1_providers else 'T2 Cloud')
        
        # Get min prices by category and tier
        summary = df[df['category'] != 'Other'].groupby(['category', 'tier', 'gpu_type']).agg({
            'price_per_gpu': ['min', 'mean', 'max', 'count']
        }).round(2)
        
        # Generate HTML
        html = """
        <html>
        <head>
            <style>
                body { font-family: 'Segoe UI', Arial, sans-serif; margin: 20px; background: #f5f5f5; }
                .slide { background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
                h1 { color: #1a1a1a; font-size: 24px; margin-bottom: 10px; }
                h2 { color: #666; font-size: 14px; font-weight: normal; margin-bottom: 20px; }
                .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-top: 20px; }
                .category { background: #f8f9fa; padding: 15px; border-radius: 8px; }
                .category h3 { color: #2c3e50; font-size: 16px; margin: 0 0 10px 0; border-bottom: 2px solid #3498db; padding-bottom: 5px; }
                table { width: 100%; border-collapse: collapse; font-size: 12px; }
                th { background: #34495e; color: white; padding: 5px; text-align: left; }
                td { padding: 5px; border-bottom: 1px solid #ecf0f1; }
                .t1 { background: #e8f4f8; }
                .t2 { background: #fff4e6; }
                .price { font-weight: bold; color: #27ae60; }
                .insight { background: #ecf0f1; padding: 15px; margin-top: 20px; border-left: 4px solid #3498db; }
                .metrics { display: flex; justify-content: space-around; margin: 15px 0; }
                .metric { text-align: center; }
                .metric-value { font-size: 24px; font-weight: bold; color: #2c3e50; }
                .metric-label { font-size: 12px; color: #7f8c8d; }
            </style>
        </head>
        <body>
            <div class="slide">
                <h1>GPU Market Intelligence: T1 vs T2 Competitive Landscape</h1>
                <h2>Week of """ + datetime.now().strftime('%B %d, %Y') + """</h2>
        """
        
        # Add metrics
        t1_data = df[df['tier'] == 'T1 CSP']
        t2_data = df[df['tier'] == 'T2 Cloud']
        
        html += """
                <div class="metrics">
                    <div class="metric">
                        <div class="metric-value">""" + str(len(t1_data['provider'].unique())) + """</div>
                        <div class="metric-label">T1 CSPs</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value">""" + str(len(t2_data['provider'].unique())) + """</div>
                        <div class="metric-label">T2 Clouds</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value">""" + str(len(df['gpu_type'].unique())) + """</div>
                        <div class="metric-label">GPU Types</div>
                    </div>
                </div>
                
                <div class="grid">
        """
        
        # Process each category
        for category in ['HBM Flagship', 'GDDR Professional', 'AI ASICs']:
            cat_data = df[df['category'] == category]
            if len(cat_data) == 0:
                continue
                
            html += f"""
                    <div class="category">
                        <h3>{category}</h3>
                        <table>
                            <tr>
                                <th>GPU</th>
                                <th>T1 Min</th>
                                <th>T2 Min</th>
                                <th>Δ</th>
                            </tr>
            """
            
            for gpu in cat_data['gpu_type'].unique()[:5]:  # Top 5 GPUs per category
                t1_min = cat_data[(cat_data['gpu_type'] == gpu) & (cat_data['tier'] == 'T1 CSP')]['price_per_gpu'].min()
                t2_min = cat_data[(cat_data['gpu_type'] == gpu) & (cat_data['tier'] == 'T2 Cloud')]['price_per_gpu'].min()
                
                if pd.notna(t1_min) and pd.notna(t2_min):
                    delta = ((t2_min - t1_min) / t1_min * 100)
                    html += f"""
                            <tr>
                                <td>{gpu}</td>
                                <td class="t1">${t1_min:.2f}</td>
                                <td class="t2">${t2_min:.2f}</td>
                                <td>{delta:+.0f}%</td>
                            </tr>
                    """
            
            html += """
                        </table>
                    </div>
            """
        
        html += """
                </div>
                
                <div class="insight">
                    <strong>Key Observations:</strong>
                    <ul style="margin: 5px 0; padding-left: 20px;">
        """
        
        # Add factual observations
        h100_t1 = df[(df['gpu_type'] == 'H100_SXM') & (df['tier'] == 'T1 CSP')]['price_per_gpu'].min()
        h100_t2 = df[(df['gpu_type'] == 'H100_SXM') & (df['tier'] == 'T2 Cloud')]['price_per_gpu'].min()
        
        if pd.notna(h100_t1) and pd.notna(h100_t2):
            html += f"<li>H100 SXM: T1 CSP minimum ${h100_t1:.2f}/GPU/hr, T2 Cloud minimum ${h100_t2:.2f}/GPU/hr</li>"
        
        html += """
                    </ul>
                </div>
            </div>
        </body>
        </html>
        """
        
        # Generate source data
        source_data = df[['provider', 'gpu_type', 'tier', 'category', 'price_per_gpu']].groupby(
            ['tier', 'category', 'gpu_type']
        ).agg({
            'price_per_gpu': ['min', 'mean', 'max', 'count']
        }).round(2).to_dict()
        
        return html, source_data
    
    def generate_proposal_2_gpu_availability_matrix(self):
        """Proposal 2: GPU Availability & Price Range Matrix"""
        df = self.get_current_pricing_data()
        df['category'] = df['gpu_type'].apply(self.categorize_gpu)
        df['tier'] = df['provider'].apply(lambda x: 'T1' if x in self.t1_providers else 'T2')
        
        # Create availability matrix
        pivot = df.pivot_table(
            values='price_per_gpu',
            index='gpu_type',
            columns='provider',
            aggfunc='min'
        )
        
        html = """
        <html>
        <head>
            <style>
                body { font-family: 'Segoe UI', Arial, sans-serif; margin: 20px; background: #f5f5f5; }
                .slide { background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
                h1 { color: #1a1a1a; font-size: 24px; margin-bottom: 10px; }
                h2 { color: #666; font-size: 14px; font-weight: normal; margin-bottom: 20px; }
                .matrix-container { margin: 20px 0; }
                .gpu-row { display: flex; align-items: center; margin: 8px 0; }
                .gpu-name { width: 120px; font-weight: bold; color: #2c3e50; font-size: 14px; }
                .provider-cells { display: flex; flex: 1; gap: 3px; }
                .cell { width: 60px; height: 30px; display: flex; align-items: center; justify-content: center; 
                        border-radius: 4px; font-size: 11px; font-weight: bold; }
                .t1-header { background: #2c3e50; color: white; padding: 5px; margin-right: 10px; }
                .t2-header { background: #34495e; color: white; padding: 5px; }
                .available-low { background: #27ae60; color: white; }
                .available-mid { background: #f39c12; color: white; }
                .available-high { background: #e74c3c; color: white; }
                .not-available { background: #ecf0f1; color: #bdc3c7; }
                .legend { display: flex; gap: 20px; margin-top: 20px; }
                .legend-item { display: flex; align-items: center; gap: 5px; }
                .legend-box { width: 20px; height: 20px; border-radius: 3px; }
                .stats-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 15px; margin: 20px 0; }
                .stat-card { background: #f8f9fa; padding: 10px; border-radius: 5px; text-align: center; }
                .stat-value { font-size: 20px; font-weight: bold; color: #2c3e50; }
                .stat-label { font-size: 11px; color: #7f8c8d; }
            </style>
        </head>
        <body>
            <div class="slide">
                <h1>GPU Availability Matrix: Cloud Provider Coverage</h1>
                <h2>Week of """ + datetime.now().strftime('%B %d, %Y') + """ - Price per GPU/hour (On-Demand)</h2>
        """
        
        # Statistics
        total_offerings = df.groupby(['provider', 'gpu_type']).size().sum()
        unique_gpus = df['gpu_type'].nunique()
        providers_count = df['provider'].nunique()
        
        html += f"""
                <div class="stats-grid">
                    <div class="stat-card">
                        <div class="stat-value">{providers_count}</div>
                        <div class="stat-label">Providers Tracked</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-value">{unique_gpus}</div>
                        <div class="stat-label">GPU Types</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-value">{total_offerings}</div>
                        <div class="stat-label">Total Offerings</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-value">{len(df[df['category'] == 'HBM Flagship']['gpu_type'].unique())}</div>
                        <div class="stat-label">HBM GPUs</div>
                    </div>
                </div>
                
                <div class="matrix-container">
        """
        
        # Focus on key GPUs
        key_gpus = ['H100_SXM', 'H200', 'B200', 'A100_SXM', 'MI300X', 'L40S', 'L4']
        
        for gpu in key_gpus:
            if gpu not in df['gpu_type'].values:
                continue
                
            gpu_data = df[df['gpu_type'] == gpu]
            html += f"""
                    <div class="gpu-row">
                        <div class="gpu-name">{gpu}</div>
                        <div class="provider-cells">
            """
            
            # T1 providers
            for provider in self.t1_providers:
                prov_data = gpu_data[gpu_data['provider'] == provider]
                if len(prov_data) > 0:
                    min_price = prov_data['price_per_gpu'].min()
                    if min_price < 3:
                        css_class = 'available-low'
                    elif min_price < 6:
                        css_class = 'available-mid'
                    else:
                        css_class = 'available-high'
                    html += f'<div class="cell {css_class}">${min_price:.2f}</div>'
                else:
                    html += '<div class="cell not-available">-</div>'
            
            html += '<div style="width: 20px;"></div>'  # Separator
            
            # T2 providers (first 5)
            for provider in self.t2_providers[:5]:
                prov_data = gpu_data[gpu_data['provider'] == provider]
                if len(prov_data) > 0:
                    min_price = prov_data['price_per_gpu'].min()
                    if min_price < 3:
                        css_class = 'available-low'
                    elif min_price < 6:
                        css_class = 'available-mid'
                    else:
                        css_class = 'available-high'
                    html += f'<div class="cell {css_class}">${min_price:.2f}</div>'
                else:
                    html += '<div class="cell not-available">-</div>'
            
            html += """
                        </div>
                    </div>
            """
        
        html += """
                </div>
                
                <div class="legend">
                    <div class="legend-item">
                        <div class="legend-box available-low"></div>
                        <span>< $3/GPU/hr</span>
                    </div>
                    <div class="legend-item">
                        <div class="legend-box available-mid"></div>
                        <span>$3-6/GPU/hr</span>
                    </div>
                    <div class="legend-item">
                        <div class="legend-box available-high"></div>
                        <span>> $6/GPU/hr</span>
                    </div>
                    <div class="legend-item">
                        <div class="legend-box not-available"></div>
                        <span>Not Available</span>
                    </div>
                </div>
            </div>
        </body>
        </html>
        """
        
        source_data = pivot.to_dict()
        return html, source_data
    
    def generate_proposal_3_market_trends(self):
        """Proposal 3: Weekly Market Movement & New Entrants"""
        conn = sqlite3.connect(self.db_path)
        
        # Get this week vs last week comparison
        query = """
        WITH this_week AS (
            SELECT 
                provider,
                gpu_type,
                CASE 
                    WHEN price_type = 'per_gpu' THEN price
                    WHEN gpu_count > 0 THEN price / gpu_count
                    ELSE price
                END as price_per_gpu
            FROM pricing_history
            WHERE DATE(snapshot_date) >= DATE('now', '-7 days')
            AND pricing_model = 'on_demand'
            AND gpu_type IS NOT NULL
        ),
        last_week AS (
            SELECT 
                provider,
                gpu_type,
                CASE 
                    WHEN price_type = 'per_gpu' THEN price
                    WHEN gpu_count > 0 THEN price / gpu_count
                    ELSE price
                END as price_per_gpu
            FROM pricing_history
            WHERE DATE(snapshot_date) BETWEEN DATE('now', '-14 days') AND DATE('now', '-8 days')
            AND pricing_model = 'on_demand'
            AND gpu_type IS NOT NULL
        )
        SELECT 
            tw.provider,
            tw.gpu_type,
            MIN(tw.price_per_gpu) as current_min,
            MIN(lw.price_per_gpu) as previous_min
        FROM this_week tw
        LEFT JOIN last_week lw ON tw.provider = lw.provider AND tw.gpu_type = lw.gpu_type
        GROUP BY tw.provider, tw.gpu_type
        """
        
        df_trends = pd.read_sql_query(query, conn)
        conn.close()
        
        # Calculate changes
        df_trends['change_pct'] = ((df_trends['current_min'] - df_trends['previous_min']) / 
                                   df_trends['previous_min'] * 100).round(1)
        
        html = """
        <html>
        <head>
            <style>
                body { font-family: 'Segoe UI', Arial, sans-serif; margin: 20px; background: #f5f5f5; }
                .slide { background: white; padding: 30px; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); }
                h1 { color: #1a1a1a; font-size: 24px; margin-bottom: 10px; }
                h2 { color: #666; font-size: 14px; font-weight: normal; margin-bottom: 20px; }
                .trends-container { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin: 20px 0; }
                .trend-section { background: #f8f9fa; padding: 15px; border-radius: 8px; }
                .trend-title { font-size: 16px; font-weight: bold; color: #2c3e50; margin-bottom: 10px; 
                             border-bottom: 2px solid #3498db; padding-bottom: 5px; }
                .trend-item { display: flex; justify-content: space-between; padding: 5px 0; 
                             border-bottom: 1px solid #ecf0f1; font-size: 13px; }
                .increase { color: #e74c3c; font-weight: bold; }
                .decrease { color: #27ae60; font-weight: bold; }
                .neutral { color: #95a5a6; }
                .new-badge { background: #3498db; color: white; padding: 2px 6px; border-radius: 3px; 
                            font-size: 10px; margin-left: 5px; }
                .summary-box { background: #ecf0f1; padding: 15px; margin-top: 20px; border-radius: 8px; }
                .metric-row { display: flex; justify-content: space-around; margin: 15px 0; }
                .metric { text-align: center; }
                .metric-value { font-size: 28px; font-weight: bold; }
                .metric-label { font-size: 12px; color: #7f8c8d; margin-top: 5px; }
            </style>
        </head>
        <body>
            <div class="slide">
                <h1>GPU Market Weekly Movement Analysis</h1>
                <h2>Week of """ + datetime.now().strftime('%B %d, %Y') + """ vs Previous Week</h2>
        """
        
        # Calculate metrics
        total_changes = len(df_trends[df_trends['change_pct'].notna()])
        increases = len(df_trends[df_trends['change_pct'] > 0])
        decreases = len(df_trends[df_trends['change_pct'] < 0])
        new_offerings = len(df_trends[df_trends['previous_min'].isna()])
        
        html += f"""
                <div class="metric-row">
                    <div class="metric">
                        <div class="metric-value increase">{increases}</div>
                        <div class="metric-label">Price Increases</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value decrease">{decreases}</div>
                        <div class="metric-label">Price Decreases</div>
                    </div>
                    <div class="metric">
                        <div class="metric-value" style="color: #3498db;">{new_offerings}</div>
                        <div class="metric-label">New Offerings</div>
                    </div>
                </div>
                
                <div class="trends-container">
                    <div class="trend-section">
                        <div class="trend-title">Notable Price Movements</div>
        """
        
        # Show top movers
        significant_changes = df_trends[df_trends['change_pct'].notna()].nlargest(5, 'change_pct', keep='all')
        for _, row in significant_changes.iterrows():
            if abs(row['change_pct']) > 1:  # Only show > 1% changes
                css_class = 'increase' if row['change_pct'] > 0 else 'decrease'
                html += f"""
                        <div class="trend-item">
                            <span>{row['provider']} - {row['gpu_type']}</span>
                            <span class="{css_class}">{row['change_pct']:+.1f}%</span>
                        </div>
                """
        
        html += """
                    </div>
                    
                    <div class="trend-section">
                        <div class="trend-title">New GPU Offerings This Week</div>
        """
        
        # Show new offerings
        new_gpus = df_trends[df_trends['previous_min'].isna()].head(5)
        for _, row in new_gpus.iterrows():
            html += f"""
                        <div class="trend-item">
                            <span>{row['provider']} - {row['gpu_type']}<span class="new-badge">NEW</span></span>
                            <span>${row['current_min']:.2f}</span>
                        </div>
            """
        
        html += """
                    </div>
                </div>
                
                <div class="summary-box">
                    <strong>Market Summary:</strong>
                    <ul style="margin: 5px 0; padding-left: 20px; font-size: 13px;">
        """
        
        # Add factual observations
        if increases > decreases:
            html += f"<li>Market trend: {increases} price increases vs {decreases} decreases observed</li>"
        else:
            html += f"<li>Market trend: {decreases} price decreases vs {increases} increases observed</li>"
        
        if new_offerings > 0:
            html += f"<li>Market expansion: {new_offerings} new GPU offerings introduced this week</li>"
        
        html += """
                    </ul>
                </div>
            </div>
        </body>
        </html>
        """
        
        source_data = df_trends.to_dict()
        return html, source_data
    
    def send_executive_summary(self, recipient=os.environ.get('EMAIL_RECIPIENTS', '').split(',')[0].strip() if os.environ.get('EMAIL_RECIPIENTS') else ''):
        """Generate and send all three proposals"""
        
        # Generate all proposals
        html1, data1 = self.generate_proposal_1_competitive_landscape()
        html2, data2 = self.generate_proposal_2_gpu_availability_matrix()
        html3, data3 = self.generate_proposal_3_market_trends()
        
        # Combine into single email
        combined_html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: 'Segoe UI', Arial, sans-serif; }}
                .proposal {{ margin: 40px 0; page-break-after: always; }}
                .divider {{ border-top: 2px solid #3498db; margin: 30px 0; }}
            </style>
        </head>
        <body>
            <h2>GPU Market Intelligence - Executive Summary Proposals</h2>
            <p>Three proposal formats for weekly market intelligence reporting:</p>
            
            <div class="proposal">
                <h3>Proposal 1: T1 vs T2 Competitive Landscape</h3>
                {html1}
            </div>
            
            <div class="divider"></div>
            
            <div class="proposal">
                <h3>Proposal 2: GPU Availability Matrix</h3>
                {html2}
            </div>
            
            <div class="divider"></div>
            
            <div class="proposal">
                <h3>Proposal 3: Weekly Market Movement</h3>
                {html3}
            </div>
            
            <div class="divider"></div>
            
            <p><strong>Source Data:</strong> Raw data exported to CSV attachments for PowerPoint reconstruction.</p>
        </body>
        </html>
        """
        
        # Save individual HTML files
        with open('/tmp/exec_summary_proposal1.html', 'w') as f:
            f.write(html1)
        with open('/tmp/exec_summary_proposal2.html', 'w') as f:
            f.write(html2)
        with open('/tmp/exec_summary_proposal3.html', 'w') as f:
            f.write(html3)
        
        # Export source data to CSV
        df = self.get_current_pricing_data()
        df.to_csv('/tmp/exec_summary_source_data.csv', index=False)
        
        # Send email
        msg = MIMEMultipart()
        msg['From'] = EMAIL_SENDER
        msg['To'] = recipient
        msg['Subject'] = f'GPU Market Intelligence - Executive Summary Proposals - {datetime.now().strftime("%Y-%m-%d")}'
        
        msg.attach(MIMEText(combined_html, 'html'))
        
        # Attach CSV
        with open('/tmp/exec_summary_source_data.csv', 'rb') as f:
            part = MIMEBase('application', 'octet-stream')
            part.set_payload(f.read())
            encoders.encode_base64(part)
            part.add_header('Content-Disposition', 'attachment; filename="gpu_market_source_data.csv"')
            msg.attach(part)
        
        # Send
        try:
            server = smtplib.SMTP('smtp.gmail.com', 587)
            server.starttls()
            server.login(EMAIL_SENDER, EMAIL_PASSWORD)
            server.send_message(msg)
            server.quit()
            print(f"✅ Executive summary sent to {recipient}")
        except Exception as e:
            print(f"❌ Failed to send email: {e}")
        
        return combined_html

def main():
    generator = ExecutiveSummaryGenerator()
    generator.send_executive_summary()
    print("Executive summary proposals generated and sent!")

if __name__ == "__main__":
    main()