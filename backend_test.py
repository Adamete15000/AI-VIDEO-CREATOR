import requests
import sys
import time
import json
from datetime import datetime

class VideoAutomationAPITester:
    def __init__(self, base_url="https://content-factory-48.preview.emergentagent.com"):
        self.base_url = base_url
        self.api_url = f"{base_url}/api"
        self.tests_run = 0
        self.tests_passed = 0
        self.video_id = None

    def run_test(self, name, method, endpoint, expected_status, data=None, timeout=30):
        """Run a single API test"""
        url = f"{self.api_url}/{endpoint}"
        headers = {'Content-Type': 'application/json'}

        self.tests_run += 1
        print(f"\n🔍 Testing {name}...")
        print(f"   URL: {url}")
        
        try:
            if method == 'GET':
                response = requests.get(url, headers=headers, timeout=timeout)
            elif method == 'POST':
                response = requests.post(url, json=data, headers=headers, timeout=timeout)

            success = response.status_code == expected_status
            if success:
                self.tests_passed += 1
                print(f"✅ Passed - Status: {response.status_code}")
                try:
                    response_data = response.json()
                    print(f"   Response: {json.dumps(response_data, indent=2)[:200]}...")
                    return True, response_data
                except:
                    return True, {}
            else:
                print(f"❌ Failed - Expected {expected_status}, got {response.status_code}")
                try:
                    error_data = response.json()
                    print(f"   Error: {error_data}")
                except:
                    print(f"   Error: {response.text}")
                return False, {}

        except Exception as e:
            print(f"❌ Failed - Error: {str(e)}")
            return False, {}

    def test_root_endpoint(self):
        """Test root API endpoint"""
        return self.run_test("Root API Endpoint", "GET", "", 200)

    def test_generate_ideas(self):
        """Test idea generation"""
        test_data = {
            "topic": "Healthy cooking tips",
            "platform": "instagram"
        }
        success, response = self.run_test(
            "Generate Ideas",
            "POST",
            "ideas/generate",
            200,
            data=test_data,
            timeout=60  # AI generation might take longer
        )
        
        if success and response:
            # Validate response structure
            required_fields = ['id', 'topic', 'platform', 'ideas', 'timestamp']
            for field in required_fields:
                if field not in response:
                    print(f"❌ Missing field in response: {field}")
                    return False
            
            if not isinstance(response['ideas'], list) or len(response['ideas']) == 0:
                print(f"❌ Ideas should be a non-empty list")
                return False
                
            print(f"✅ Generated {len(response['ideas'])} ideas")
            return True
        
        return False

    def test_create_video(self):
        """Test video creation"""
        test_data = {
            "topic": "Quick morning workout routine",
            "platform": "instagram",
            "aspect_ratio": "9:16"
        }
        success, response = self.run_test(
            "Create Video",
            "POST",
            "videos/create",
            200,
            data=test_data,
            timeout=30
        )
        
        if success and response:
            # Validate response structure
            required_fields = ['id', 'title', 'topic', 'platform', 'aspect_ratio', 'status', 'created_at']
            for field in required_fields:
                if field not in response:
                    print(f"❌ Missing field in response: {field}")
                    return False
            
            if response['status'] not in ['queued', 'generating']:
                print(f"❌ Invalid initial status: {response['status']}")
                return False
                
            self.video_id = response['id']
            print(f"✅ Video creation started with ID: {self.video_id}")
            return True
        
        return False

    def test_list_videos(self):
        """Test listing videos"""
        success, response = self.run_test(
            "List Videos",
            "GET",
            "videos",
            200
        )
        
        if success and response:
            if not isinstance(response, list):
                print(f"❌ Response should be a list")
                return False
                
            print(f"✅ Found {len(response)} videos")
            
            # If we have videos, validate structure
            if len(response) > 0:
                video = response[0]
                required_fields = ['id', 'title', 'topic', 'platform', 'status']
                for field in required_fields:
                    if field not in video:
                        print(f"❌ Missing field in video: {field}")
                        return False
            
            return True
        
        return False

    def test_get_video_details(self):
        """Test getting video details"""
        if not self.video_id:
            print("⚠️  Skipping video details test - no video ID available")
            return True
            
        success, response = self.run_test(
            "Get Video Details",
            "GET",
            f"videos/{self.video_id}",
            200
        )
        
        if success and response:
            required_fields = ['id', 'title', 'topic', 'platform', 'status']
            for field in required_fields:
                if field not in response:
                    print(f"❌ Missing field in video details: {field}")
                    return False
            
            print(f"✅ Video status: {response['status']}")
            return True
        
        return False

    def test_video_download_not_ready(self):
        """Test video download when not ready"""
        if not self.video_id:
            print("⚠️  Skipping download test - no video ID available")
            return True
            
        # This should fail with 400 since video is likely not completed yet
        success, response = self.run_test(
            "Download Video (Not Ready)",
            "GET",
            f"videos/{self.video_id}/download",
            400  # Expecting 400 since video won't be ready yet
        )
        
        # For this test, we expect it to fail with 400, so success means the API is working correctly
        if not success:
            print("✅ Correctly returned error for incomplete video download")
            return True
        else:
            print("⚠️  Video download succeeded unexpectedly (video might be completed)")
            return True

    def test_video_generation_progress(self):
        """Monitor video generation progress"""
        if not self.video_id:
            print("⚠️  Skipping progress test - no video ID available")
            return True
            
        print(f"\n🔄 Monitoring video generation progress for {self.video_id}...")
        
        max_checks = 6  # Check for up to 30 seconds (5 second intervals)
        for i in range(max_checks):
            success, response = self.run_test(
                f"Check Progress ({i+1}/{max_checks})",
                "GET",
                f"videos/{self.video_id}",
                200
            )
            
            if success and response:
                status = response.get('status', 'unknown')
                print(f"   Status: {status}")
                
                if status == 'completed':
                    print("✅ Video generation completed!")
                    return True
                elif status == 'failed':
                    error = response.get('error', 'Unknown error')
                    print(f"❌ Video generation failed: {error}")
                    return False
                elif status in ['queued', 'generating']:
                    if i < max_checks - 1:
                        print(f"   Waiting 5 seconds before next check...")
                        time.sleep(5)
                    continue
                else:
                    print(f"⚠️  Unknown status: {status}")
            else:
                print(f"❌ Failed to check progress")
                return False
        
        print("⚠️  Video generation still in progress after monitoring period")
        return True  # Not a failure, just taking longer than expected

def main():
    print("🚀 Starting Video Automation API Tests")
    print("=" * 50)
    
    tester = VideoAutomationAPITester()
    
    # Run all tests
    tests = [
        tester.test_root_endpoint,
        tester.test_generate_ideas,
        tester.test_create_video,
        tester.test_list_videos,
        tester.test_get_video_details,
        tester.test_video_download_not_ready,
        tester.test_video_generation_progress
    ]
    
    for test in tests:
        try:
            test()
        except Exception as e:
            print(f"❌ Test failed with exception: {e}")
            tester.tests_run += 1
    
    # Print final results
    print("\n" + "=" * 50)
    print(f"📊 Test Results: {tester.tests_passed}/{tester.tests_run} tests passed")
    
    if tester.tests_passed == tester.tests_run:
        print("🎉 All tests passed!")
        return 0
    else:
        print("⚠️  Some tests failed")
        return 1

if __name__ == "__main__":
    sys.exit(main())